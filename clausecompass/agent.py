"""ClauseCompass — Indonesian contract-clause risk agent, traced with Sentry.

Two versions share one harness:
  v1  tool `scan_clause` truncates clause text to 280 chars before scoring.
      A negation/risk phrase past char 280 is invisible -> falsely LOW risk.
  v2  tool scans the full clause in overlapping chunks and merges signals.

Model: any OpenAI-compatible endpoint (env LLM_BASE_URL / LLM_API_KEY /
LLM_MODEL). Without a key the agent falls back to a deterministic local
summariser so the demo always runs; token usage is then estimated and
labelled as such in the span attributes.
"""
import json, os, re, time, urllib.request, uuid
import sentry_sdk

AGENT = "ClauseCompass"
RISK_PHRASES = {
    "sepihak": 3, "tanpa pemberitahuan": 3, "tidak dapat dibatalkan": 3,
    "denda": 2, "ganti rugi": 2, "melepaskan hak": 3, "selamanya": 2,
    "otomatis diperpanjang": 2, "biaya tersembunyi": 2, "wajib membayar": 2,
    "tidak bertanggung jawab": 3, "perubahan sepihak": 3,
}
NEGATIONS = ("tidak", "bukan", "tanpa", "dilarang", "wajib", "harus")

def init_sentry():
    sentry_sdk.init(
        dsn=os.environ.get("SENTRY_DSN") or None,
        traces_sample_rate=1.0,
        environment=os.environ.get("SENTRY_ENV", "dev-challenge"),
    )

def _span(op, name, attrs=None):
    a = {"sentry.op": op}
    if attrs: a.update(attrs)
    return sentry_sdk.start_span(name=name, attributes=a)

# ---------------- tools ----------------
def scan_clause_v1(text: str) -> dict:
    """BUGGY: only the first 280 characters are scored."""
    seen = text[:280]
    hits = {p: w for p, w in RISK_PHRASES.items() if p in seen.lower()}
    return {"chars_total": len(text), "chars_scanned": len(seen),
            "truncated": len(text) > 280, "signals": hits,
            "score": sum(hits.values())}

def scan_clause_v2(text: str) -> dict:
    """FIXED: overlapping 280-char chunks cover the whole clause."""
    chunks = [text[i:i+280] for i in range(0, max(len(text), 1), 200)]
    hits = {}
    for c in chunks:
        for p, w in RISK_PHRASES.items():
            if p in c.lower(): hits[p] = w
    return {"chars_total": len(text), "chars_scanned": len(text),
            "truncated": False, "chunks": len(chunks), "signals": hits,
            "score": sum(hits.values())}

def lookup_rule(topic: str) -> dict:
    rules = {
        "perubahan sepihak": "Perubahan syarat sepihak tanpa persetujuan konsumen adalah klausula baku terlarang (UU 8/1999 Pasal 18).",
        "denda": "Denda harus proporsional dan disebutkan nominal/persentasenya di awal.",
        "melepaskan hak": "Pelepasan hak konsumen atas ganti rugi termasuk klausula baku yang dilarang.",
    }
    for k, v in rules.items():
        if k in topic.lower(): return {"topic": k, "rule": v}
    return {"topic": topic, "rule": "Tidak ada aturan spesifik di basis mini; nilai dari sinyal risiko."}

TOOLS = {"scan_clause_v1": scan_clause_v1, "scan_clause_v2": scan_clause_v2,
         "lookup_rule": lookup_rule}

def run_tool(name, args):
    with _span("gen_ai.execute_tool", f"execute_tool {name}", {
        "gen_ai.operation.name": "execute_tool", "gen_ai.agent.name": AGENT,
        "gen_ai.tool.name": name, "gen_ai.tool.type": "function",
        "gen_ai.tool.call.arguments": json.dumps(args, ensure_ascii=False)[:2000],
    }) as span:
        t0 = time.time()
        try:
            result = TOOLS[name](**args)
        except Exception as e:
            span.set_attribute("error.type", type(e).__name__)
            span.set_attribute("sentry.status", "internal_error")
            raise
        span.set_attribute("gen_ai.tool.call.result",
                           json.dumps(result, ensure_ascii=False)[:2000])
        span.set_attribute("app.tool.duration_ms", round((time.time()-t0)*1000, 2))
        if isinstance(result, dict) and "truncated" in result:
            span.set_attribute("app.scan.truncated", result["truncated"])
            span.set_attribute("app.scan.chars_total", result["chars_total"])
            span.set_attribute("app.scan.chars_scanned", result["chars_scanned"])
            span.set_attribute("app.scan.score", result["score"])
        return result

# ---------------- model ----------------
def call_model(prompt: str) -> dict:
    base = os.environ.get("LLM_BASE_URL", "https://crowllm.com/v1")
    key = os.environ.get("LLM_API_KEY", "")
    model = os.environ.get("LLM_MODEL", "gemini-2.5-pro:free")
    with _span("gen_ai.chat", f"chat {model}", {
        "gen_ai.operation.name": "chat", "gen_ai.agent.name": AGENT,
        "gen_ai.provider.name": "openai-compatible",
        "gen_ai.request.model": model,
        "gen_ai.input.messages": json.dumps(
            [{"role": "user", "content": prompt[:2000]}], ensure_ascii=False),
    }) as span:
        if not key:
            text = ("Ringkasan lokal (tanpa model): " + prompt.splitlines()[-1][:300])
            usage = {"input_tokens": len(prompt)//4, "output_tokens": len(text)//4,
                     "estimated": True}
        else:
            wire = os.environ.get("LLM_WIRE", "chat")
            if wire == "responses":
                body = json.dumps({"model": model, "input": [
                    {"role": "system", "content": "Kamu penilai risiko klausul kontrak Indonesia. Jawab singkat Bahasa Indonesia: tingkat risiko (RENDAH/SEDANG/TINGGI) + alasan 2 kalimat."},
                    {"role": "user", "content": prompt}]}).encode()
                path = "/responses"
            else:
                body = json.dumps({"model": model, "messages": [
                    {"role": "system", "content": "Kamu penilai risiko klausul kontrak Indonesia. Jawab singkat Bahasa Indonesia: tingkat risiko (RENDAH/SEDANG/TINGGI) + alasan 2 kalimat."},
                    {"role": "user", "content": prompt}]}).encode()
                path = "/chat/completions"
            headers = {"Authorization": f"Bearer {key}",
                       "Content-Type": "application/json"}
            if os.environ.get("LLM_EXTRA_HEADER"):
                k, _, v = os.environ["LLM_EXTRA_HEADER"].partition(":")
                headers[k.strip()] = v.strip()
            req = urllib.request.Request(base + path, data=body, headers=headers)
            data = None
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=120) as r:
                        data = json.load(r)
                    break
                except Exception as e:
                    span.set_attribute(f"app.model.retry_{attempt}", str(e)[:120])
                    time.sleep(2 * (attempt + 1))
            if data is None:
                span.set_attribute("sentry.status", "internal_error")
                raise RuntimeError("model endpoint unavailable after 3 attempts")
            if wire == "responses":
                text = data.get("output_text") or "".join(
                    c.get("text", "") for o in data.get("output", [])
                    for c in o.get("content", []) if isinstance(c, dict))
                u = data.get("usage") or {}
                usage = {"input_tokens": u.get("input_tokens", 0),
                         "output_tokens": u.get("output_tokens", 0),
                         "estimated": False}
            else:
                text = data["choices"][0]["message"]["content"]
                u = data.get("usage") or {}
                usage = {"input_tokens": u.get("prompt_tokens", 0),
                         "output_tokens": u.get("completion_tokens", 0),
                         "estimated": False}
            span.set_attribute("gen_ai.response.model", data.get("model", model))
        span.set_attribute("gen_ai.usage.input_tokens", usage["input_tokens"])
        span.set_attribute("gen_ai.usage.output_tokens", usage["output_tokens"])
        span.set_attribute("app.usage.estimated", usage["estimated"])
        span.set_attribute("gen_ai.output.messages", json.dumps(
            [{"role": "assistant", "content": text[:2000]}], ensure_ascii=False))
        return {"text": text, "usage": usage, "model": model}

# ---------------- agent loop ----------------
def assess(clause: str, version: str = "v2") -> dict:
    conv = f"clausecompass-{version}-{uuid.uuid4().hex[:8]}"
    try:
        sentry_sdk.ai.set_conversation_id(conv)
    except Exception:
        pass
    with _span("gen_ai.invoke_agent", f"invoke_agent {AGENT}", {
        "gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": AGENT,
        "gen_ai.conversation.id": conv, "app.agent.version": version,
        "gen_ai.input.messages": json.dumps(
            [{"role": "user", "content": clause[:2000]}], ensure_ascii=False),
        "gen_ai.tool.definitions": json.dumps(list(TOOLS)),
    }) as span:
        t0 = time.time()
        scan = run_tool(f"scan_clause_{version}", {"text": clause})
        top = max(scan["signals"], key=scan["signals"].get) if scan["signals"] else "umum"
        rule = run_tool("lookup_rule", {"topic": top})
        prompt = (f"Klausul: {clause}\nSinyal risiko terdeteksi: {scan['signals']} "
                  f"(skor {scan['score']}, terpindai {scan['chars_scanned']}/{scan['chars_total']} karakter).\n"
                  f"Aturan terkait: {rule['rule']}\nNilai risiko klausul ini.")
        model = call_model(prompt)
        level = "TINGGI" if scan["score"] >= 6 else "SEDANG" if scan["score"] >= 3 else "RENDAH"
        out = {"version": version, "conversation_id": conv, "level": level,
               "scan": scan, "rule": rule, "model_text": model["text"],
               "usage": model["usage"],
               "latency_s": round(time.time()-t0, 3)}
        span.set_attribute("app.result.level", level)
        span.set_attribute("app.result.score", scan["score"])
        span.set_attribute("app.result.truncated", scan["truncated"])
        span.set_attribute("gen_ai.usage.input_tokens", model["usage"]["input_tokens"])
        span.set_attribute("gen_ai.usage.output_tokens", model["usage"]["output_tokens"])
        span.set_attribute("gen_ai.output.messages", json.dumps(
            [{"role": "assistant", "content": model["text"][:2000]}], ensure_ascii=False))
        return out
