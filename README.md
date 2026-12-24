# 권한별 청크 조회 RAG

로그인한 사람이 **지금** 볼 수 있는 자료만 찾아 답하는 사내 문서 챗봇입니다. FastAPI, HTML 한 장, PostgreSQL(Neon, pgvector), PyJWT, OpenAI SDK로 만들었습니다. 회사와 문서는 모두 가상입니다.

같은 질문을 세 계정으로 했을 때의 실제 화면입니다.

| 계정 | "연봉 조정 일정과 인상률을 알려 주세요" |
|---|---|
| mina (`public`) | 해마다 한 번 조정한다는 것까지만 답함 |
| joon (`staff`) | 3월 조정, 4월 급여 반영까지 답함 |
| sora (`admin`) | 인상률 4.5%까지 답함 |

![sora가 질문하면 관리자용 문서까지 근거로 답한다](docs/images/04-ask-sora.png)

## 토큰은 누구인지만 증명하고, 무엇을 볼 수 있는지는 매번 DB가 정한다

오늘 수업에서 이 문장 하나는 꼭 가져가세요.

### 권한은 두 테이블의 컬럼에 있다

사용자 행에는 `role`이, 청크 행에는 `level`이 있습니다. 아래는 이해를 돕는 예시 행입니다.

```
app_users                      chunks
id | username | role           id | heading     | level
 2 | minji    | staff          11 | 휴가 안내    | public
                               12 | 수당 기준    | staff
                               13 | 급여 테이블  | admin
```

```sql
-- user_id만 JWT에서 꺼내고, 권한은 지금 DB 값을 씁니다
SELECT c.* FROM rbac_lab.chunks c
JOIN rbac_lab.app_users u ON u.id = :user_id
WHERE c.level = 'public'
   OR (c.level = 'staff' AND u.role IN ('staff','admin'))
   OR u.role = 'admin';
```

minji는 11번과 12번을 봅니다. 관리자가 minji의 `role`을 `public`으로 바꾸면 다음 조회부터 11번만 나옵니다. SQL도 토큰도 그대로인데 결과가 바뀝니다.

실제 코드도 같은 모양입니다. [`search.py`](search.py)의 `READABLE_CHUNKS`가 이 조건이고 키워드 검색, 벡터 검색, 인용 원문 조회가 모두 이것을 씁니다.

### 세션에서 JWT로 바뀌는 것과 그대로인 것

| | 지난 수업: 세션 | 이번 수업: JWT |
|---|---|---|
| 인증: 누구인가 | 서버가 세션에 사용자 ID를 기억한다 | 토큰의 서명과 만료를 검증하고 사용자 ID를 꺼낸다 |
| 로그인 상태를 두는 곳 | 서버 | 브라우저가 토큰을 들고 있다 |
| 서버가 여러 대일 때 | 세션 저장소를 함께 써야 한다 | 같은 서명 키만 있으면 된다 |
| 즉시 로그아웃·폐기 | 세션을 지우면 끝난다 | 어렵다. 만료 전 토큰은 계속 유효하다 |
| **인가: 무엇을 볼 수 있나** | **DB의 현재 권한** | **DB의 현재 권한** (그대로) |

> **매번 DB를 볼 거면 JWT를 왜 쓰나요?**
> 신원을 확인할 때 세션 저장소가 필요 없기 때문입니다. 대신 이미 나간 토큰을 바로 폐기하기 어려워 만료 시간을 짧게 둡니다.

### 권한을 토큰에 들고 있으면 안 되는 이유

토큰은 발급한 순간의 사진과 같습니다. DB에서 권한을 내려도 사진은 바뀌지 않습니다.

```mermaid
sequenceDiagram
    participant J as joon
    participant S as 서버
    participant D as DB
    Note over J,D: 09:00 로그인, 토큰에 role=staff
    Note over D: 09:10 관리자가 joon을 public으로 강등
    J->>S: 09:11 같은 토큰으로 질문
    Note over S: 토큰의 role을 믿으면<br/>10:00 만료까지 staff 자료가 나간다
    S->>D: 09:11 joon의 현재 role은?
    D-->>S: public
    S-->>J: public 자료로만 답변
```

## 수업 순서

1. [프로젝트 주 전 의견 수렴](#1-프로젝트-주-전-의견-수렴)
2. [세션에서 JWT로](#2-세션에서-jwt로)
3. [청크와 메타정보 저장](#3-청크와-메타정보-저장)
4. [권한별 청크 조회](#4-권한별-청크-조회)
5. [LLM에게 거르라고 시키면 안 되는 이유](#5-llm에게-거르라고-시키면-안-되는-이유)
6. [JWT의 role로 계속 조회하면 안 되는 이유](#6-jwt의-role로-계속-조회하면-안-되는-이유)

---

## 1. 프로젝트 주 전 의견 수렴

코드를 보기 전에 네 가지를 먼저 묻습니다. 답변 양식은 [docs/survey.md](docs/survey.md)에 있습니다.

1. 콘텐츠 주제에서 만들고 싶은 서비스는 무엇인가요?
2. 가장 자신 없는 부분은 어디인가요? (기획·프론트·API·LLM·DB·배포)
3. Git으로 협업하거나 PR을 주고받은 경험이 있나요?
4. RFP에 꼭 적혀 있었으면 하는 것은 무엇인가요?

## 2. 세션에서 JWT로

지난 수업에서는 Streamlit 세션에 사용자 ID를 올려 두었습니다. 이번에는 서버가 서명한 토큰을 브라우저에 주고, 브라우저가 요청마다 `Authorization: Bearer <토큰>` 헤더로 보냅니다.

```mermaid
sequenceDiagram
    participant B as 브라우저
    participant S as 서버
    participant D as DB
    B->>S: 아이디와 비밀번호
    S->>D: 비밀번호 해시 확인
    S-->>B: 서명한 JWT
    B->>S: 질문 + JWT
    S->>S: 서명과 만료 검증
    S->>D: 현재 role과 볼 수 있는 청크 조회
    S-->>B: 답변
```

토큰에 담는 값은 네 개입니다.

| 이름 | 내용 | 서버가 쓰는 곳 |
|---|---|---|
| `sub` | 사용자 ID | 누구인지 확인 |
| `exp` | 만료 시각 | 지났으면 401 |
| `iat` | 발급 시각 | 참고 |
| `role` | 발급할 때의 권한 | **판단에 쓰지 않음.** 6단계 비교를 위해 넣어 둠 |

JWT의 내용은 암호화되지 않습니다. 누구나 열어 볼 수 있으니 비밀을 담지 않습니다. 서명은 내용이 바뀌지 않았다는 것만 보장합니다.

코드는 [`auth.py`](auth.py)에 있습니다. `make_token`이 발급하고 `read_token`이 검증합니다. `algorithms=["HS256"]`을 서버가 직접 정해 두어야 서명 없는 토큰을 막습니다. 비밀번호는 Argon2id 해시로만 저장합니다.

![로그인 화면](docs/images/01-login.png)

**확인하기**

- 비밀번호를 틀리면 "아이디 또는 비밀번호가 맞지 않습니다."가 나옵니다. 없는 아이디도 같은 문구입니다.
- 로그인하면 위쪽에 `지금 DB 권한`과 `토큰에 적힌 권한`이 나란히 보입니다.

## 3. 청크와 메타정보 저장

문서를 소제목 단위로 자른 조각이 청크입니다. 원문은 [`data/documents.json`](data/documents.json)에 있습니다. 휴가, 재택근무, 연봉, 신제품, 보안 다섯 주제마다 `public`, `staff`, `admin` 문서가 하나씩 있어 모두 15개 문서, 30개 청크입니다.

| 메타정보 | 컬럼 | 쓰는 곳 |
|---|---|---|
| 문서 제목 | `documents.title` | 인용 표시 |
| 등급 | `chunks.level` | 권한 조건 |
| 위치 | `chunks.position`, `chunks.heading` | 원문에서 찾아가기 |
| 버전 | `documents.version` | 내용이 바뀌면 청크 다시 넣기 |
| 수정 시각 | `documents.updated_at` | 자료를 언제 고쳤는지 표시 |

테이블은 [`schema.sql`](schema.sql)이 만듭니다. 다른 실습 앱의 테이블과 섞이지 않도록 모두 `rbac_lab` 스키마에 두고 SQL에도 `rbac_lab.`을 붙입니다.

**확인하기** Neon SQL Editor에서 실행합니다. 청크 하나에 메타정보가 모두 붙어 나옵니다.

```sql
SELECT c.id, d.title, c.level, c.position, c.heading, d.version, d.updated_at
FROM rbac_lab.chunks c
JOIN rbac_lab.documents d ON d.id = c.document_id
ORDER BY c.id LIMIT 5;
```

**테이블에서 직접 보기** Neon Data Editor에서 `rbac_lab.chunks`를 열면 청크마다 `level`이 들어 있습니다. 같은 행에 원문(`content`)과 벡터(`embedding`)도 함께 있습니다.

![Neon Data Editor의 chunks 테이블. 30개 청크 행마다 level 열에 public, staff, admin이 들어 있다](docs/images/10-neon-data-editor.png)

## 4. 권한별 청크 조회

권한 조건은 검색 SQL의 `WHERE`에 있습니다. 볼 수 없는 청크는 DB 밖으로 나오지 않습니다.

```mermaid
flowchart LR
    Q[질문 + JWT] --> U[사용자 ID 확인]
    U --> S[(검색 SQL<br/>role과 level 비교)]
    S --> C[볼 수 있는<br/>청크만]
    C --> L[LLM 답변]
```

| 상태 | 검색 | 답변 |
|---|---|---|
| `OPENAI_API_KEY` 없음 | 키워드 검색 | 원문 발췌 |
| 키 있음 + `embed.py` 실행 | 벡터 검색 (`text-embedding-3-small`, 1536차원) | LLM 답변 (`CHAT_MODEL`) |

두 검색 모두 `READABLE_CHUNKS`를 씁니다. 상위 4개를 뽑은 **뒤** 파이썬에서 거르면 안 됩니다. 4개가 모두 관리자 문서라면 볼 수 있는 자료가 있는데도 결과가 비어 버립니다.

같은 질문에 mina와 joon은 이렇게 다른 답을 받습니다.

![mina는 public 자료 하나만 근거로 쓴다](docs/images/02-ask-mina.png)

![joon은 staff 자료까지 근거로 쓴다](docs/images/03-ask-joon.png)

키가 없을 때는 위쪽에 `키워드 검색 · 원문 발췌`라고 표시됩니다.

![키가 없을 때의 화면](docs/images/08-no-key.png)

**확인하기** 세 계정으로 같은 질문을 하고, 답변 아래 자료 목록의 등급을 비교합니다.

## 5. LLM에게 거르라고 시키면 안 되는 이유

모든 청크를 넘기고 "이 사용자는 staff이니 admin 자료는 말하지 마"라고 적으면 어떻게 될까요?

- 프롬프트는 부탁이지 잠금장치가 아닙니다. 질문을 바꿔 가며 물으면 새어 나오기도 합니다.
- 답변에 안 나와도 비밀 자료는 이미 외부 API로 전송됐습니다.
- 같은 질문에도 답이 달라지므로 "절대 안 나온다"를 테스트로 보장할 수 없습니다.

LLM이 받지 않은 내용은 새어 나갈 수도 없습니다. `test_llm_receives_only_readable_chunks`가 LLM에 넘어간 청크를 직접 확인합니다.

## 6. JWT의 role로 계속 조회하면 안 되는 이유

바뀌는 것은 두 가지입니다. 사람의 권한이 바뀌기도 하고, 문서의 등급이 바뀌기도 합니다.

### 눈으로 비교하기

```powershell
.\.venv\Scripts\python.exe compare_token_role.py
```

```
1. joon이 staff일 때 로그인해서 토큰을 받았다.
2. 관리자가 joon을 public으로 내렸다. 토큰은 아직 만료되지 않았다.
3. 같은 토큰으로 '연봉' 문서를 찾는다.

[잘못된 방식: 토큰의 role(staff)을 믿음]
  public | 연봉과 복지 소개 (지원자용)
  staff  | 연봉 조정 안내 (직원용)

[이 앱의 방식: 사용자 행의 현재 role을 읽음]
  public | 연봉과 복지 소개 (지원자용)
```

잘못된 방식은 이 스크립트에만 있습니다. 권한 변경도 트랜잭션 안에서 하고 되돌리므로 실제 계정은 그대로입니다.

### 화면으로 시연하기

1. 창 하나에서 joon으로 로그인해 "연봉 조정 일정과 인상률을 알려 주세요"를 묻고, `staff` 자료 링크를 눌러 원문을 엽니다.
2. 다른 창에서 sora로 로그인해 `권한 관리`를 누르고 joon을 `public`으로 바꿉니다.
3. joon 창에서 로그아웃하지 않고 왼쪽의 지난 대화를 다시 누릅니다. 위쪽에 두 권한이 다르다는 노란 안내가 뜹니다. 인용 링크도 다시 엽니다.
4. 끝나면 joon을 `staff`로 돌려놓습니다. 답변이 다시 보입니다.

![sora가 joon을 public으로 바꾼 화면](docs/images/05-admin.png)

![joon은 재로그인하지 않았지만 지난 답변과 원문이 모두 막혔다](docs/images/06-demoted.png)

다시 물어도 이제 `public` 자료만 찾습니다.

![강등된 뒤 같은 질문을 다시 한 화면](docs/images/07-demoted-ask.png)

### 이미 나온 인용 링크와 지난 답변

검색만 막으면 끝이 아닙니다. 어제 받은 답변과 링크가 남아 있습니다.

```mermaid
flowchart LR
    A[지난 대화 열기] --> B[저장된 청크 ID]
    B --> C{지금 전부<br/>볼 수 있나?}
    C -->|예| D[답변과 링크]
    C -->|아니요| E[답변 본문까지 가림]
```

- 대화에는 청크 원문을 따로 복사하지 않고 **청크 ID**만 저장합니다. LLM이 쓴 답변 글은 저장됩니다.
- 답변 글에는 원문 내용이 녹아 있습니다. 그래서 근거 중 하나라도 볼 수 없게 되면 답변까지 가립니다.
- 인용 링크를 누르면 `/api/chunks/{id}`가 그때의 권한을 다시 검사합니다.
- 권한 없는 번호와 없는 번호에 모두 "자료를 찾을 수 없습니다."(404)라고 답합니다. 403을 주면 자료가 있다는 사실이 드러납니다.
- 대화는 주인만 봅니다. 관리자도 남의 대화는 열 수 없습니다.

이미 화면에 떠 있거나 사용자가 복사해 둔 글까지 지울 수는 없습니다. 서버는 다음 요청부터 막습니다.
