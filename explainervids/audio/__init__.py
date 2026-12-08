"""Audio pipeline for ExplainerVids: Kokoro TTS, faster-whisper verification, and timeline mixing."""

from explainervids.audio.models import check_model_urls, ensure_kokoro_models, get_models_dir
from explainervids.audio.timeline import build_timeline, load_timeline
from explainervids.audio.tts import apply_pronounce, load_project_config, synthesize_project
from explainervids.audio.verify import evaluate_transcript, normalize_for_compare, verify_project

__all__ = [
    "apply_pronounce",
    "build_timeline",
    "check_model_urls",
    "ensure_kokoro_models",
    "evaluate_transcript",
    "get_models_dir",
    "load_project_config",
    "load_timeline",
    "normalize_for_compare",
    "synthesize_project",
    "verify_project",
]
