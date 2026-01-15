import os
import fitz
import pymupdf
import pymupdf4llm
import requests
from fastapi import FastAPI, Body, UploadFile, File
from fastapi.openapi.utils import status_code_ranges
from pydantic import BaseModel
from starlette.datastructures import QueryParams
from starlette.requests import Request
from starlette.responses import Response, RedirectResponse, JSONResponse
from fastapi import HTTPException

app = FastAPI()



RAG_SERVER_URL= os.getenv("RAG_SERVER_URL","http://rag_server:8888")
OLLAMA_server_URL=os.getenv("OLLAMA_SERVER_URL","http://ollama:11434")

full_text=""

@app.get("/hello")
def hello():
    return {"message": "Hello World from backend"}


class LogInUser(BaseModel):
    username: str
    password: str

users=[]
users.append(LogInUser(username="neeko", password="1234"))
users.append(LogInUser(username="neekoggorijjim", password="12345678"))
users.append(LogInUser(username="ggorijjim", password="5678"))

@app.post("/login")
def login(user: LogInUser=Body(...)):
    ok = any(u.username == user.username and u.password==user.password for u in users)
    if not ok:
        return JSONResponse({"ok":False, "reason":"Invalid username or password"},status_code=401)
    res = JSONResponse({"ok":True, "username":user.username})
    res.set_cookie("username",user.username,httponly=True)
    return res

def get_current_user(request: Request)->str:
    username=request.cookies.get("username")
    if not username:
        raise HTTPException(status_code=401,detail="로그인 필요")

    if username not in [u.username for u in users]:
        raise HTTPException(status_code=401,detail="다시")

    return username

@app.get("/me")
def me(request: Request):
    username = get_current_user(request)
    return {"ok":True,"username":username}


@app.post("/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    global full_text
    # 1) 쿠키 사용자 인증
    username = get_current_user(request)

    # 2) PDF만 허용 (content-type은 클라이언트가 속일 수 있어서 확장자도 같이 체크)
    filename = (file.filename or "").lower()
    if not filename.endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDF 파일만 업로드 가능합니다")

    if file.content_type not in (None, "application/pdf"):
        # 일부 클라이언트는 content_type이 None인 경우도 있어 None은 허용
        raise HTTPException(status_code=400, detail="content-type이 PDF가 아닙니다")

    # 3) 저장 없이 메모리에서 바이트로 읽기
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="빈 파일입니다")

    # 4) PyMuPDF로 바이트 스트림 열고 → pymupdf4llm로 Markdown 텍스트 추출
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        full_text = pymupdf4llm.to_markdown(doc)  # 문서 전체를 Markdown 텍스트로
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"PDF 파싱 실패: {e}")
    finally:
        try:
            doc.close()
        except Exception:
            pass

    # 여기서 full_text 변수를 원하는 대로 후처리/저장(DB 등)하면 됨
    # 지금은 예시로 일부 정보만 반환
    return {
        "ok": True,
        "user": username,
        "chars": len(full_text),
        "preview": full_text[:500],  # 너무 길면 잘라서
    }


def upload_to_rag(full_text:str,chunk_size:int=500):
    r=requests.post(f"{RAG_SERVER_URL}/upload",json={"full_text":full_text,"chunk_size":chunk_size},timeout=180)
    r.raise_for_status()
    return r.json()


def ask_rag(query:str):
    r=requests.post(
        f"{OLLAMA_server_URL}/query",json={"query":query},timeout=180
    )
    r.raise_for_status()
    return r.json()
class QueryRequest(BaseModel):
    query: str

@app.post("/query")
#queryParam 은 GET 요청이 정보를 요청할 때 조건을 보내는 방식(경로를 통해)
def query(request:Request,body:QueryRequest=Body(...)):
    username=get_current_user(request)

    global full_text
    if not full_text or len(full_text.strip())==0:
        raise HTTPException(status_code=400,detail="업로드 먼저")

    upload_result=upload_to_rag(full_text,chunk_size=500)

    answer_result=ask_rag(body.query)
    return {"ok":True, "user":username,"upload_to_lag":upload_result,"query":body.query,"answer":answer_result}