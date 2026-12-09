"""Public response-service reproduction; no private data, DB, or model weights."""
from pathlib import Path
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import types

HERE = Path(__file__).resolve().parent
config = types.ModuleType('app.core.config')
config.settings = types.SimpleNamespace(MODEL_CHECKPOINT_PATH='', MODEL_BASE_NAME='demo-no-model')
sys.modules['app.core.config'] = config
spec = importlib.util.spec_from_file_location('public_chat_service', HERE/'src/chat_service.py')
service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)
rows = []
def record(case, expected, actual):
    assert actual == expected, case
    rows.append({'case': case, 'passed': True, 'output': actual})

record('session_A_first', service.SCENARIO_TEMPLATES['sleep']['lines'][0], service.generate_chat_response('잠', 'synthetic-A'))
record('session_B_independent', service.SCENARIO_TEMPLATES['sleep']['lines'][0], service.generate_chat_response('잠', 'synthetic-B'))
record('session_A_next', service.SCENARIO_TEMPLATES['sleep']['lines'][1], service.generate_chat_response('이어 이야기', 'synthetic-A'))
service.generate_chat_response('리셋', 'synthetic-A')
record('reset_restarts_scenario', service.SCENARIO_TEMPLATES['sleep']['lines'][0], service.generate_chat_response('잠', 'synthetic-A'))
with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
    # Point the original loader at an empty directory; the original exception branch runs.
    service.scripts_path = Path(tmp)
    response = service.generate_chat_response('합성 입력')
record('missing_model_fallback', '안녕하세요. 합성 입력에 대해 이야기해보고 싶으시군요. 좀 더 자세히 말씀해 주실 수 있을까요?', response)
result = {'kind':'synthetic public-code reproduction', 'scope':'scenario state and fallback; no model inference, authentication or database test', 'cases':rows}
(HERE/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('capstone: 5 checks passed')
