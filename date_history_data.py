"""Read-only export of dated text from designated annual Notion child pages.
The exported date/text/link are PUBLIC on the existing GitHub Pages website.
No AI calls, no raw API response or credentials are written.
"""
import json
import os
import re
import time
import unicodedata
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import UUID
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parent
API = "https://api.notion.com/v1"
VERSION = "2025-09-03"
HEX_ID = r"[0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
TEXT_TYPES = {"paragraph","bulleted_list_item","numbered_list_item","to_do","toggle","callout","quote","heading_1","heading_2","heading_3"}
CONTAINERS = TEXT_TYPES | {"column_list","column","table","table_row"}
# Block traversal is limited to the designated annual pages; never follow linked pages.
MAX_PAGES = 100
MAX_CALLS = 250
MAX_ENTRIES = 10000
MAX_TEXT = 2000

class NotionError(Exception):
    pass

def uuid_text(value):
    try:
        return str(UUID(str(value)))
    except (TypeError,ValueError,AttributeError):
        return ""

def page_id(value):
    value = str(value or "").strip()
    if re.fullmatch(HEX_ID,value):
        return uuid_text(value)
    try:
        u=urlsplit(value)
        host=(u.hostname or "").lower()
        if u.scheme!="https" or not (host in {"notion.so","www.notion.so","notion.com","www.notion.com","notion.site"} or host.endswith(".notion.site")):
            return ""
        # Only the final page path; ?v= and #block are not page IDs.
        path=u.path.rstrip("/").rsplit("/",1)[-1]
        match=re.search(r"("+HEX_ID+r")$",path)
        return uuid_text(match.group(1)) if match else ""
    except ValueError:
        return ""

def year_of(title):
    # Emoji keycaps such as 2️⃣4️⃣ -> 24. Preserve the actual source text.
    title=unicodedata.normalize("NFKC",str(title or "")).replace("\ufe0f","").replace("\u20e3","")
    title=re.sub(r"(?<=\d)\s+(?=\d)","",title)
    match=re.search(r"(?<!\d)(20\d{2}|\d{2})\s*년?\s*데이트\s*기록(?!\w)",title)
    if not match:
        return None
    y=int(match.group(1));return y if y>=2000 else 2000+y

def notion_url(pid,bid=None):
    p=uuid_text(pid);b=uuid_text(bid)
    if not p: return ""
    return "https://www.notion.so/"+p.replace("-","")+("#"+b.replace("-","") if b else "")

def richtext(value):
    if not isinstance(value,list): return ""
    return "".join(str(x.get("plain_text",x.get("text",{}).get("content",""))) for x in value if isinstance(x,dict))

def parse_line(year,line):
    line=line.strip()
    # MMDD, MM.DD, M/D, MM-DD, M월 D일. Date must be the first item.
    m=re.match(r"^(?:(\d{2})(\d{2})|(\d{1,2})[./-](\d{1,2})|(\d{1,2})\s*월\s*(\d{1,2})\s*일)(?:\s+|\s*[:–—]\s*)(.+)$",line)
    if not m: return None
    month,day=next((int(m.group(i)),int(m.group(i+1))) for i in (1,3,5) if m.group(i) is not None)
    try: d=date(year,month,day)
    except ValueError: return None
    text=m.group(7).strip()
    if not text: return None
    return d.isoformat(),text[:MAX_TEXT]

class Notion:
    def __init__(self,token):
        self.token=token
        self.calls=0
        self.last=0.0
    def get(self,path,params):
        for attempt in range(2):
            if self.calls>=MAX_CALLS: raise NotionError("요청 상한")
            wait=.4-(time.monotonic()-self.last)
            if wait>0: time.sleep(wait)
            self.calls+=1
            self.last=time.monotonic()
            req=Request(API+path+"?"+urlencode(params),headers={"Authorization":"Bearer "+self.token,"Notion-Version":VERSION,"Accept":"application/json"})
            try:
                with urlopen(req,timeout=12) as r:
                    if urlsplit(r.geturl()).hostname!="api.notion.com": raise NotionError("응답 주소 오류")
                    body=r.read(6_000_001)
                    if len(body)>6_000_000: raise NotionError("응답 크기 상한")
                    obj=json.loads(body)
                if not isinstance(obj,dict) or not isinstance(obj.get("results"),list):
                    raise NotionError("응답 형식 오류")
                return obj
            except HTTPError as exc:
                status=exc.code
                if attempt==0 and (status==429 or status>=500):
                    try: delay=int(exc.headers.get("Retry-After","2"))
                    except (ValueError,TypeError): delay=2
                    time.sleep(max(2,min(15,delay)));continue
                raise NotionError("HTTP "+str(status)) from None
            except (URLError,TimeoutError):
                if attempt==0: time.sleep(2);continue
                raise NotionError("네트워크 연결 실패") from None
            except (ValueError,UnicodeError):
                raise NotionError("응답 형식 오류") from None
        raise NotionError("조회 실패")
    def children(self,bid):
        bid=uuid_text(bid)
        if not bid: raise NotionError("페이지 ID 형식 오류")
        cursor=None;seen=set()
        while True:
            params={"page_size":100}
            if cursor: params["start_cursor"]=cursor
            response=self.get("/blocks/"+bid+"/children",params)
            for row in response["results"]:
                if isinstance(row,dict) and not row.get("archived") and not row.get("in_trash"):
                    yield row
            if not response.get("has_more"): break
            cursor=response.get("next_cursor")
            if not isinstance(cursor,str) or not cursor or cursor in seen: raise NotionError("페이지네이션 오류")
            seen.add(cursor)

def walk_blocks(client,pid,depth=0):
    if depth>12: raise NotionError("블록 깊이 상한")
    for b in client.children(pid):
        typ=b.get("type")
        if typ in TEXT_TYPES or typ=="table_row":
            yield b
        if typ in CONTAINERS and b.get("has_children"):
            yield from walk_blocks(client,b.get("id"),depth+1)

def collect(client,root):
    pages=[];entries=[];partial=False
    # Root's paragraphs and unrelated child pages are deliberately excluded.
    for b in client.children(root):
        if b.get("type")!="child_page": continue
        title=b.get("child_page",{}).get("title","")
        year=year_of(title);pid=uuid_text(b.get("id"))
        if year is not None and pid:
            pages.append((year,pid))
    if len(pages)>MAX_PAGES: raise NotionError("연도 페이지 상한")
    years=set()
    for year,pid in sorted(set(pages)):
        try:
            batch=[]
            for block in walk_blocks(client,pid):
                typ=block.get("type");payload=block.get(typ,{})
                if typ=="table_row":
                    text=" ".join(richtext(cell) for cell in payload.get("cells",[]))
                else:
                    text=richtext(payload.get("rich_text",[]))
                # A single Notion paragraph can contain multiple dated lines.
                for line in text.splitlines():
                    result=parse_line(year,line)
                    if result:
                        day,content=result
                        batch.append({"date":day,"text":content,"url":notion_url(pid,block.get("id"))})
                        if len(entries)+len(batch)>MAX_ENTRIES: raise NotionError("기록 수 상한")
            entries.extend(batch);years.add(year)
            print(f"{year}년 데이트 기록: {len(batch)}건")
        except NotionError as exc:
            partial=True
            print(f"{year}년 조회 실패: {exc}")
    entries.sort(key=lambda x:x["date"],reverse=True)
    return sorted(years,reverse=True),entries,partial

def main():
    # Existing calendar integration token is reused; optionally isolate by specifying a separate token.
    token=(os.getenv("NOTION_DATE_HISTORY_TOKEN","").strip() or os.getenv("NOTION_CALENDAR_TOKEN","").strip())
    raw_root=os.getenv("NOTION_DATE_HISTORY_PAGE_ID","").strip()
    root=page_id(raw_root)
    output={"version":1,"status":"unconfigured","updated_at":datetime.now(KST).isoformat(timespec="seconds"),"years":[],"records":[]}
    if token and root:
        try:
            years,entries,partial=collect(Notion(token),root)
            output.update(status="partial" if partial else ("ok" if years else "no_pages"),years=years,records=entries)
            print(f"데이트 기록: {len(years)}개 연도 / {len(entries)}건 / Gemini 호출 0회")
        except NotionError as exc:
            output["status"]="unavailable";print(f"데이트 기록 조회 실패: {exc}")
        except Exception:
            output["status"]="unavailable";print("데이트 기록 조회 실패: 예상하지 못한 응답")
    elif raw_root and not root:
        output["status"]="invalid_config";print("데이트 기록 상위 페이지 URL/ID 형식 확인 필요")
    else:
        print("데이트 기록: 인증키 또는 상위 페이지 미설정")
    tmp=ROOT/"date_history_data.tmp"
    tmp.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(ROOT/"date_history_data.json")

if __name__=="__main__":
    main()
