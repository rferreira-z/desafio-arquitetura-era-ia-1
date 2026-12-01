import os

OPENAI_API_KEY = os.environ["FAKE_OPENAI_KEY"]
ANTHROPIC_API_KEY = os.environ["FAKE_ANTHROPIC_KEY"]

OPENAI_BASE_URL = "http://provider-fake:8090/openai/v1"
ANTHROPIC_BASE_URL = "http://provider-fake:8090/anthropic"

# Piloto: a classificação já passa pelo AI Gateway, por capacidade lógica.
GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_API_KEY = os.environ["GATEWAY_API_KEY"]
CLASSIFY_CAPABILITY = "classify-ticket"

# A extração roda na OpenAI; a sugestão e o relatório, na Anthropic.
EXTRACTION_MODEL = "gpt-fake-large"
SUGGESTION_MODEL = "claude-fake-large"
REPORT_MODEL = "claude-fake-large"

MAX_OUTPUT_TOKENS = 2000

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
