"""
챗봇 응답 생성 서비스
기존 chat_inference.py의 generate_response 함수를 재사용
"""
import sys
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from app.core.config import settings

# 프로젝트 루트는 backend/app/services에서 세 단계 위
base_path = Path(__file__).resolve().parents[2]
project_root = base_path.parent
scripts_path = project_root / "scripts" / "inference"
sys.path.insert(0, str(scripts_path))

# 모델 경로 환경 변수 보장 (chat_inference가 참조)
os.environ.setdefault("MODEL_CHECKPOINT_PATH", settings.MODEL_CHECKPOINT_PATH)
os.environ.setdefault("MODEL_BASE_NAME", settings.MODEL_BASE_NAME)

# 모델은 전역으로 한 번만 로딩
_model_loaded = False
_generate_response_func = None

# 시나리오 상태 관리
SCENARIO_TEMPLATES: Dict[str, Dict[str, List[str]]] = {
    "sleep": {
        "keywords": ["잠", "수면", "불면"],
        "lines": [
            "요즘 잠이 잘 오지 않아 많이 지치셨겠어요.",
            "혹시 잠을 방해하는 걱정이나 상황이 있었는지 여쭤봐도 될까요?",
            "잠들기 전에 호흡을 가다듬거나 몸을 풀어 주는 루틴을 시도해 보는 건 어떨까요?"
        ],
    },
    "family": {
        "keywords": ["가족", "부모", "형제", "자매", "가족관계"],
        "lines": [
            "가족 사이가 편치 않을 땐 마음이 많이 무거웠을 것 같아요.",
            "최근에 어떤 이야기에서 마음이 상하셨는지 들려주실 수 있을까요?",
            "작은 진심이라도 전달할 수 있는 순간을 만들어 보거나 편지를 활용해 보는 건 어떨까요?"
        ],
    },
    "work": {
        "keywords": ["직장", "회사", "업무", "일이", "상사", "동료"],
        "lines": [
            "직장에서 겪는 압박 때문에 많이 힘드셨겠어요.",
            "특히 어떤 순간이나 인물이 스트레스를 크게 주는지 함께 살펴볼까요?",
            "가능하다면 업무 우선순위를 조정하거나 믿을 수 있는 동료와 마음을 나누어 보는 것도 도움이 될 수 있어요."
        ],
    },
    "relationship": {
        "keywords": ["친구", "대인관계", "사람들", "관계", "갈등"],
        "lines": [
            "사람 관계에서 생긴 갈등 때문에 마음이 복잡하셨겠어요.",
            "어떤 계기로 서로 마음이 멀어졌다고 느끼셨나요?",
            "상대의 입장도 들어 보면서 동시에 나를 지키는 경계를 세워 보는 건 어떨까요?"
        ],
    },
    "mood": {
        "keywords": ["우울", "불안", "걱정", "공황", "무기력"],
        "lines": [
            "마음이 무겁고 불안한 순간이 이어져서 많이 지치셨겠어요.",
            "이런 감정이 특히 크게 올라오는 때가 언제인지 함께 이야기해 볼까요?",
            "지금처럼 마음을 털어놓는 것만으로도 큰 용기를 내고 계신 거예요."
        ],
    },
    "burnout": {
        "keywords": ["힘들", "답답", "막막", "지쳤"],
        "lines": [
            "오랫동안 혼자 버티느라 정말 힘드셨겠어요.",
            "어떤 말이나 사건이 특히 마음을 무겁게 만들었는지 들려주시겠어요?",
            "지지해 주는 사람들과 조금이라도 마음을 나누며 숨을 고르는 시간을 가져보셨으면 합니다."
        ],
    },
}

SCENARIO_STOP_KEYWORDS = {"끝", "종료", "리셋", "reset"}
_scenario_states: Dict[str, Dict[str, object]] = {}

def _load_model():
    """모델 로딩 (한 번만)"""
    global _model_loaded, _generate_response_func
    
    if _model_loaded:
        return _generate_response_func
    
    try:
        # chat_inference 모듈 import
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "chat_inference",
            scripts_path / "chat_inference.py"
        )
        chat_inference = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(chat_inference)
        
        _generate_response_func = chat_inference.generate_response
        _model_loaded = True
        return _generate_response_func
    except Exception as e:
        print(f"모델 로딩 실패: {e}")
        # Fallback 함수
        def fallback_response(user_input: str, max_length: int = 70) -> str:
            return f"안녕하세요. {user_input}에 대해 이야기해보고 싶으시군요. 좀 더 자세히 말씀해 주실 수 있을까요?"
        _generate_response_func = fallback_response
        _model_loaded = True
        return _generate_response_func


def _find_scenario(user_input: str) -> Optional[Tuple[str, List[str]]]:
    text = user_input.strip().lower()
    for scenario_name, config in SCENARIO_TEMPLATES.items():
        if any(keyword in text for keyword in config["keywords"]):
            return scenario_name, config["lines"]
    return None


def _reset_scenario(session_id: str) -> None:
    _scenario_states.pop(session_id, None)


def _get_scenario_response(session_id: str, user_input: str) -> Optional[str]:
    normalized = user_input.strip().lower()
    if not normalized:
        return None

    if normalized in SCENARIO_STOP_KEYWORDS:
        _reset_scenario(session_id)
        return "시나리오 안내를 종료할게요. 이제 자유롭게 이야기해 주세요."

    state = _scenario_states.get(session_id)
    if state:
        lines: List[str] = state["lines"]  # type: ignore[index]
        step: int = state["step"]  # type: ignore[index]
        if step < len(lines):
            response = lines[step]
            state["step"] = step + 1
            if state["step"] >= len(lines):
                _reset_scenario(session_id)
            return response
        _reset_scenario(session_id)

    scenario_match = _find_scenario(user_input)
    if scenario_match:
        scenario_name, lines = scenario_match
        if lines:
            _scenario_states[session_id] = {
                "name": scenario_name,
                "lines": lines,
                "step": 1,
            }
            if len(lines) == 1:
                _reset_scenario(session_id)
            return lines[0]
    return None

def generate_chat_response(user_input: str, session_id: Optional[str] = None) -> str:
    """챗봇 응답 생성"""
    try:
        if session_id:
            scenario_response = _get_scenario_response(session_id, user_input)
            if scenario_response:
                return scenario_response

        generate_func = _load_model()
        response = generate_func(user_input, max_length=70)
        return response
    except Exception as e:
        print(f"응답 생성 오류: {e}")
        return "죄송합니다. 잠시 후 다시 시도해 주세요."

