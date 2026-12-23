"""AXA SecureGPT connection (axallm 0.11.1, from the Ausweis extraction): text prompts and page images."""
import base64
import io
import warnings

from axallm.securegpt.v2.providers import OpenAIProvider
from axallm.securegpt.v2.securegpt import SecureGPT

# The model is fixed here and is part of the cache key (llm_intent.py): a new model asks every stack again.
MODEL = "gpt-4o-2024-08-06"
TEMPERATURE = 0.0  # axallm expects a float; check again before using a GPT-5.x model
SEED = 42
MAX_ATTEMPTS = 5
RETRY_DELAYS_SECONDS = [1, 2, 4, 8]
# Page images (signature/signature_check.py), as in the Ausweis extraction
MIN_SHORT_SIDE_PX = 1024
MAX_LONG_SIDE_PX = 2400
JPEG_QUALITY = 92
MAX_PAYLOAD_BYTES = 4_000_000
FALLBACK_JPEG_QUALITIES = [80, 65]
FALLBACK_SCALE_FACTORS = [0.75, 0.5]

# axallm declares SecureGPTResponse.parsed as None and stores the response_model answer there: pydantic warns on every
# call and prints part of the answer (personal data) to the terminal and the log.
warnings.filterwarnings("ignore", message="Pydantic serializer warnings", category=UserWarning)


def create_securegpt_client():
    return SecureGPT(provider=OpenAIProvider(), model=MODEL,
                     cache_prompts=True, seed=SEED, temperature=TEMPERATURE, debug=False)


def is_retryable_securegpt_error(error):
    text = str(error).lower()
    markers = ["routing failed", "backend not available", "backend unavailable",
               "esg120", "timeout", "timed out", "connection reset",
               "temporarily unavailable", "too many requests", "rate limit"]
    markers += [f"{prefix}: {code}" for prefix in ("error code", "status code")
                for code in (429, 500, 502, 503, 504)]
    return any(marker in text for marker in markers)


# ---------------------------------------------------------------------------
# Page images
# ---------------------------------------------------------------------------

def encode_jpeg(image, quality):
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def resize_page(image):
    from PIL import Image
    scale = max(1.0, MIN_SHORT_SIDE_PX / min(image.size))
    scale = min(scale, MAX_LONG_SIDE_PX / max(image.size))
    if scale == 1.0:
        return image
    size = tuple(max(1, round(side * scale)) for side in image.size)
    return image.resize(size, Image.Resampling.LANCZOS)


def fit_payload(image):
    from PIL import Image
    for quality in [JPEG_QUALITY, *FALLBACK_JPEG_QUALITIES]:
        data_url = encode_jpeg(image, quality)
        if len(data_url) <= MAX_PAYLOAD_BYTES:
            return data_url
    for factor in FALLBACK_SCALE_FACTORS:
        size = tuple(max(1, round(side * factor)) for side in image.size)
        data_url = encode_jpeg(image.resize(size, Image.Resampling.LANCZOS), FALLBACK_JPEG_QUALITIES[-1])
        if len(data_url) <= MAX_PAYLOAD_BYTES:
            return data_url
    raise ValueError(f"Image payload cannot be reduced below {MAX_PAYLOAD_BYTES} bytes.")


def normalize_page_image(image_path):
    """JPEG data URL of a page for user_image (PIL only here: the text prompts do not need it)."""
    from PIL import Image, ImageOps
    with Image.open(image_path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    return fit_payload(resize_page(image))
