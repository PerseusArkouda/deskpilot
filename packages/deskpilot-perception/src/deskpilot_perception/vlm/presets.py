from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    name: str
    base_url: str
    default_model: str
    suggested_models: tuple[str, ...]
    notes: str


@dataclass(frozen=True)
class GroundingTemplate:
    id: str
    name: str
    coordinate_mode: str  # auto | norm_1000 | norm_1 | pixels
    system_prompt: str
    user_prompt_all: str
    user_prompt_target: str


PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "lmstudio": ProviderPreset(
        id="lmstudio",
        name="LM Studio (Local Server)",
        base_url="http://localhost:1234/v1",
        default_model="qwen3-vl-8b-instruct",
        suggested_models=(
            "qwen3-vl-8b-instruct",
            "qwen3-vl-4b-instruct",
            "fara-7b",
            "ui-tars-7b-dpo",
            "qwen3-vl-30b-a3b",
        ),
        notes="Load a GGUF VLM (e.g., Qwen3-VL-8B-Instruct or Fara-7B) with mmproj enabled and start the Local Server.",
    ),
    "ollama": ProviderPreset(
        id="ollama",
        name="Ollama (OpenAI Compatible)",
        base_url="http://localhost:11434/v1",
        default_model="qwen3-vl:8b",
        suggested_models=("qwen3-vl:8b", "qwen3-vl:4b", "internvl3.5:8b"),
        notes="Run `ollama pull qwen3-vl:8b` and ensure Ollama is listening on port 11434.",
    ),
    "llamacpp": ProviderPreset(
        id="llamacpp",
        name="llama.cpp (llama-server)",
        base_url="http://localhost:8080/v1",
        default_model="qwen3-vl-8b-instruct",
        suggested_models=("qwen3-vl-8b-instruct", "fara-7b", "ui-tars-7b-dpo"),
        notes="Start llama-server with `--mmproj` and `-b 4096 -ub 4096` for fast multimodal inference.",
    ),
    "lemonade": ProviderPreset(
        id="lemonade",
        name="Lemonade Server (Vulkan / NPU)",
        base_url="http://localhost:8000/v1",
        default_model="Qwen3-VL-8B-Instruct-GGUF",
        suggested_models=("Qwen3-VL-8B-Instruct-GGUF", "Qwen3-VL-4B-Instruct-GGUF", "Fara-7B-GGUF"),
        notes="Hardware-accelerated local server via Vulkan or AMD/Intel NPU.",
    ),
    "custom": ProviderPreset(
        id="custom",
        name="Custom OpenAI-Compatible Endpoint",
        base_url="http://localhost:8000/v1",
        default_model="",
        suggested_models=(),
        notes="Any vLLM, SGLang, OpenRouter, or custom /v1/chat/completions vision endpoint.",
    ),
}


GROUNDING_TEMPLATES: dict[str, GroundingTemplate] = {
    "qwen3_vl": GroundingTemplate(
        id="qwen3_vl",
        name="Qwen3-VL (0-1000 BBox JSON)",
        coordinate_mode="norm_1000",
        system_prompt=(
            "You are a precise desktop UI grounding engine. Return ONLY valid JSON with no prose. "
            "Use normalized 0..1000 coordinates [x1, y1, x2, y2] relative to the image."
        ),
        user_prompt_all=(
            "Detect up to 15 most important visible interactive UI elements (search boxes, main video/article links, "
            "primary buttons, inputs). Return a compact single-line JSON array with NO markdown fences: "
            '[{"role":"Button","name":"...","bbox_2d":[x1,y1,x2,y2],"confidence":0.95}].'
        ),
        user_prompt_target=(
            'Locate the EXACT bounding box of "{query}" (button, input, icon, link, label, reply, paragraph, or section). '
            'If "{query}" refers to a multi-line reply, paragraph, card, or section, include the FULL bounding box from the first line to the last line. '
            'Return ONLY a single-line JSON array with NO markdown fences: '
            '[{"role":"...","name":"{query}","bbox_2d":[x1,y1,x2,y2],"confidence":0.95}]. '
            'If not visible on screen, return [].'
        ),
    ),
    "fara_cua": GroundingTemplate(
        id="fara_cua",
        name="Fara-7B (Computer Use Agent)",
        coordinate_mode="auto",
        system_prompt=(
            "You are a computer-use visual grounding assistant. Identify exact clickable target coordinates "
            "and bounding boxes in JSON format only."
        ),
        user_prompt_all=(
            "List key interactive elements in this screenshot as JSON array: "
            '[{"role":"Button","name":"...","bbox_2d":[x1,y1,x2,y2]}].'
        ),
        user_prompt_target=(
            'Find the UI target "{query}" on screen. '
            'Respond ONLY with JSON: {"name":"{query}","coordinate":[x,y],"bbox_2d":[x1,y1,x2,y2]}.'
        ),
    ),
    "ui_tars": GroundingTemplate(
        id="ui_tars",
        name="UI-TARS (Point / Start-Box)",
        coordinate_mode="norm_1000",
        system_prompt=(
            "You are a GUI agent. Output precise grounding coordinates in 0..1000 scale "
            "using click(start_box='(x,y)') or JSON."
        ),
        user_prompt_all=(
            "List interactive UI elements as JSON array: "
            '[{"role":"Button","name":"...","bbox_2d":[x1,y1,x2,y2]}].'
        ),
        user_prompt_target="Locate and click: {query}. Output start_box='(x,y)'.",
    ),
    "generic_json": GroundingTemplate(
        id="generic_json",
        name="Generic JSON (Auto Scale)",
        coordinate_mode="auto",
        system_prompt=(
            "You analyze desktop screenshots and return strictly valid JSON without markdown explanation."
        ),
        user_prompt_all=(
            "Identify up to 25 interactive UI elements. "
            'Return JSON: {"elements":[{"role":"Button","name":"...","bbox":[x1,y1,x2,y2]}]}.'
        ),
        user_prompt_target=(
            'Locate the UI target "{query}". '
            'Return JSON: {"elements":[{"role":"Button","name":"{query}","point":[x,y],"bbox":[x1,y1,x2,y2]}]}.'
        ),
    ),
    "custom": GroundingTemplate(
        id="custom",
        name="Custom Prompt Template",
        coordinate_mode="auto",
        system_prompt="Return ONLY JSON describing detected UI elements and coordinates.",
        user_prompt_all='Return JSON array: [{"role":"Button","name":"...","bbox_2d":[x1,y1,x2,y2]}].',
        user_prompt_target='Find "{query}" and return JSON: {"name":"{query}","point":[x,y]}.',
    ),
}

# Backwards-compatible alias for earlier configs.
_TEMPLATE_ALIASES = {"qwen2_5_vl": "qwen3_vl"}


def get_template(template_id: str) -> GroundingTemplate:
    resolved = _TEMPLATE_ALIASES.get(template_id, template_id)
    return GROUNDING_TEMPLATES.get(resolved, GROUNDING_TEMPLATES["qwen3_vl"])
