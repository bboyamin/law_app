import os
import requests
import urllib3
import re
import streamlit as st
from urllib3.util.retry import Retry
from requests.adapters import HTTPAdapter
from dotenv import load_dotenv

# ==========================================
# 0. 초기 세팅 및 네트워크 안정화
# ==========================================
st.set_page_config(page_title="용인시 자치법규 AI 어시스턴트", page_icon="🏛️", layout="wide")
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
load_dotenv()

LAW_API_KEY = os.getenv("LAW_API_KEY")
AI_API_KEY = os.getenv("FACTCHAT_API_KEY")
AI_BASE_URL = os.getenv("FACTCHAT_BASE_URL")

@st.cache_resource
def get_network_session():
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=0.5, status_forcelist=[429, 500, 502, 503, 504])
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

session = get_network_session()
headers = {"Connection": "close"}

# ==========================================
# 1. 핵심 로직 함수들
# ==========================================
@st.cache_data(show_spinner=False)
def search_law_list(keyword):
    url = "https://www.law.go.kr/DRF/lawSearch.do"
    params = {"OC": LAW_API_KEY, "target": "ordin", "type": "JSON", "query": f"용인시 {keyword}", "display": 15}
    try:
        res = session.get(url, params=params, headers=headers, verify=False, timeout=15)
        res.raise_for_status()
        law_list = res.json().get("OrdinSearch", {}).get("law", [])
        return [law_list] if isinstance(law_list, dict) else law_list
    except Exception as e:
        st.error(f"법령 검색 오류: {e}")
        return []

def get_law_full_text(mst_id):
    url = "https://www.law.go.kr/DRF/lawService.do"
    params = {"OC": LAW_API_KEY, "target": "ordin", "MST": mst_id, "type": "JSON"}
    try:
        res = session.get(url, params=params, headers=headers, verify=False, timeout=20)
        res.raise_for_status()
        jomun_block = res.json().get("LawService", {}).get("조문", {})
        
        full_text_lines = []
        def extract_text(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if isinstance(v, str) and k.endswith("내용"):
                        cleaned = v.strip()
                        if cleaned: full_text_lines.append(cleaned)
                    else: extract_text(v)
            elif isinstance(node, list):
                for item in node: extract_text(item)
                    
        extract_text(jomun_block)
        return "\n".join(full_text_lines)
    except Exception as e:
        st.error(f"본문 추출 오류: {e}")
        return ""

def format_citations(text):
    pattern = r'\[([^\]]+)\]'
    replacement = r'<span style="color: #1E88E5; font-size: 0.85em; font-weight: bold;">[\1]</span>'
    return re.sub(pattern, replacement, text)

# ==========================================
# 2. 세션 상태 관리
# ==========================================
if "messages" not in st.session_state:
    st.session_state.messages = []
if "context_text" not in st.session_state:
    st.session_state.context_text = ""
if "selected_laws" not in st.session_state:
    st.session_state.selected_laws = []

# ==========================================
# 3. 화면 UI: 좌측 사이드바
# ==========================================
with st.sidebar:
    st.header("🔍 자치법규 검색(다중 선택 가능)")
    
    with st.form("search_form"):
        keyword = st.text_input("검색어 입력 (예: 주차장, 정보화, 여비 등)")
        search_submitted = st.form_submit_button("조회")

    if search_submitted:
        if keyword:
            with st.spinner("용인시 자치법규 검색 중..."):
                st.session_state.search_results = search_law_list(keyword)
        else:
            st.warning("검색어를 입력해주세요.")

    if "search_results" in st.session_state and st.session_state.search_results:
        result_count = len(st.session_state.search_results)
        st.success(f"✅ 총 **{result_count}**건의 자료가 검색되었습니다.")
        
        law_options = {law['자치법규명']: law['자치법규일련번호'] for law in st.session_state.search_results}
        
        selected_names = st.multiselect(
            "분석할 자료를 모두 선택하세요! (교차 검증):", 
            options=list(law_options.keys())
        )
        
        st.divider()
        if st.button("📥 선택한 자료 본문 병합하기", use_container_width=True):
            if not selected_names:
                st.warning("최소 1개 이상의 지료을 선택해주세요.")
            else:
                with st.spinner("전문 다운로드 및 병합 중..."):
                    aggregated = ""
                    total_len = 0
                    for name in selected_names:
                        mst_id = law_options[name]
                        text = get_law_full_text(mst_id)
                        aggregated += f"\n\n=== [{name}] ===\n{text}"
                        total_len += len(text)
                    
                    st.session_state.context_text = aggregated
                    st.session_state.selected_laws = selected_names
                    st.session_state.messages = [] 
                    st.success(f"총 {total_len:,}자 병합 완료! 우측에서 질문하세요.")

# ==========================================
# 4. 화면 UI: 메인 화면 (AI 채팅)
# ==========================================
st.title("🏛️ 용인시 자치법규 AI 어시스턴트")

if not st.session_state.context_text:
    st.info("👈 좌측 패널에서 관련 자치법규를 검색하고 본문을 병합해주세요.")
else:
    st.caption("📑 **현재 분석 중인 자료:** " + ", ".join(st.session_state.selected_laws))

    # ★ 수정 포인트 1: 과거 대화 기록을 렌더링할 때도 원문 보기 UI 유지
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            if msg["role"] == "assistant":
                st.markdown(format_citations(msg["content"]), unsafe_allow_html=True)
                
                # 아코디언(Expander) 내부에 300px 고정 높이의 스크롤 컨테이너 생성
                with st.expander("🔍 클릭하여 근거 원문 확인하기"):
                    with st.container(height=300):
                        st.text(msg.get("context", "원문 데이터가 없습니다."))
            else:
                st.markdown(msg["content"])

    # 질문 입력 및 AI 응답
    if prompt := st.chat_input("병합된 자료에 대해 질문하세요..."):
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant"):
            with st.spinner("AI가 조례와 시행규칙을 교차 검토 중입니다..."):
                system_prompt = f"""
                당신은 용인시청 수석 법무 검토관이다.
                아래 제공된 [복수 조례 및 시행규칙 전문]을 완벽하게 병합하여 분석하라.
                
                [법무 검토 필수 지침]
                1. 교차 검증: '조례'와 '시행규칙'이 모두 제공된 경우, 반드시 두 법령을 연계하여 누락 없이 종합적인 답변을 작성하라.
                2. 하위 규정 탐색: 조례 내용 중 "자세한 사항은 규칙으로 정한다"는 취지가 있다면, 시행규칙의 세부 내용을 반드시 포함하라.
                3. 명확한 출처 표기: 답변의 모든 팩트 뒤에는 반드시 대괄호를 사용하여 정확한 법령명과 조항을 표기하라. (예: ...해야 한다. [용인시 가로수 조성 및 관리 조례 제3조 제2항])
                4. 환각 방지: 규정에 없는 내용은 유추하지 말고 '명시되어 있지 않다'라고 답변하라.
                5. 말투: 전문적이고 간결한 '다'체를 사용하라.
                
                [복수 조례 및 시행규칙 전문 시작]
                {st.session_state.context_text}
                [복수 조례 및 시행규칙 전문 끝]
                """
                
                payload = {
                    "model": "gpt-5.4",
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt}
                    ]
                }
                
                try:
                    res = session.post(
                        f"{AI_BASE_URL}/chat/completions", 
                        headers={"Authorization": f"Bearer {AI_API_KEY}", "Content-Type": "application/json"},
                        json=payload, verify=False, timeout=60
                    )
                    res.raise_for_status()
                    answer = res.json()['choices'][0]['message']['content']
                    
                    st.markdown(format_citations(answer), unsafe_allow_html=True)
                    
                    # ★ 수정 포인트 2: 새 응답 아래에 원문 보기 UI 즉시 렌더링
                    with st.expander("🔍 클릭하여 근거 원문 확인하기"):
                        with st.container(height=300):
                            st.text(st.session_state.context_text)
                            
                    # 대화 기록 저장 시 당시의 context(원문)도 함께 저장하여 기록 유지
                    st.session_state.messages.append({
                        "role": "assistant", 
                        "content": answer, 
                        "context": st.session_state.context_text
                    })
                except Exception as e:
                    st.error(f"❌ LLM 통신 오류: {e}")