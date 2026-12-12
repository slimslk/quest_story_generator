import ollama
import os
import yaml

_CLIENTS: dict[str | None, ollama.Client] = {}


def load_config(path=None):
    path = path or os.environ.get("STORY_CONFIG", "config.yaml")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _client(cfg):
    host = os.environ.get("OLLAMA_HOST") or cfg.get("host") or None
    if host not in _CLIENTS:
        _CLIENTS[host] = ollama.Client(host=host)
    return _CLIENTS[host]


def _options(cfg, temperature, num_predict, temp_bump, extra):
    options = {k: v for k, v in cfg.get("options", {}).items() if v is not None}
    if extra:
        options.update({k: v for k, v in extra.items() if v is not None})
    if temperature is not None:
        options["temperature"] = temperature
    if "temperature" in options and temp_bump:
        options["temperature"] = round(min(options["temperature"] + temp_bump, 1.15), 3)
    if num_predict:
        options["num_predict"] = num_predict
    return options


def _log(cfg, r):
    if cfg.get("verbosity", 1) >= 2:
        dur = (r.eval_duration or 0) / 1e9
        print(f"    tokens: prompt={r.prompt_eval_count or 0} out={r.eval_count or 0} "
              f"gen={dur:.1f}s", flush=True)


def _chat_stream(cfg, *, messages, format_schema=None, think=False, options=None):
    """Stream tokens from Ollama to avoid HTTP proxy read timeouts (e.g. Cloudflare 524)
    while returning the full assembled message content and final metadata chunk."""
    kwargs = {
        "model": cfg["model"],
        "messages": messages,
        "think": think,
        "options": options,
        "stream": True,
    }
    if format_schema is not None:
        kwargs["format"] = format_schema
    parts = []
    last_chunk = None
    for chunk in _client(cfg).chat(**kwargs):
        last_chunk = chunk
        msg = getattr(chunk, "message", None)
        if msg and getattr(msg, "content", None):
            parts.append(msg.content)
    if last_chunk is not None:
        _log(cfg, last_chunk)
    return "".join(parts).strip()


def chat_json(cfg, system, user, schema_model, temperature=None,
              num_predict=None, temp_bump=0.0, extra_options=None, think=None):
    content = _chat_stream(
        cfg,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user}],
        format_schema=schema_model.model_json_schema(),
        think=cfg.get("think", False) if think is None else think,
        options=_options(cfg, temperature, num_predict, temp_bump, extra_options),
    )
    return schema_model.model_validate_json(content)


def chat_text(cfg, system, user, temperature=None, num_predict=None,
              temp_bump=0.0, extra_options=None, think=None):
    return _chat_stream(
        cfg,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user}],
        think=cfg.get("think", False) if think is None else think,
        options=_options(cfg, temperature, num_predict, temp_bump, extra_options),
    )
