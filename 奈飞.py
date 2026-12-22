#!/usr/bin/python
# -*- coding: utf-8 -*-
import urllib.request as _u_req
import urllib.parse as _u_parse
import urllib.error as _u_err
import html.parser as _html_parser
import ssl as _ssl
import re as _re

# ---------- requests 兼容 ----------
class _Resp(object):
    def __init__(self, url, content, status=200, headers=None):
        self.url = url
        self.content = content or b""
        self.status_code = status
        self.headers = headers or {}
        self.ok = 200 <= status < 400
        self.encoding = None
        self.apparent_encoding = "utf-8"
    @property
    def text(self):
        enc = self.encoding or self.apparent_encoding or "utf-8"
        try:
            return self.content.decode(enc, "replace")
        except Exception:
            return self.content.decode("utf-8", "replace")
    def json(self):
        import json as _j
        return _j.loads(self.text)
    def iter_content(self, chunk_size=4096):
        yield self.content[:chunk_size]

class _Session(object):
    def __init__(self):
        self.headers = {}
        self.proxies = {}
        self.cookies = {}
    def _do(self, method, url, **kw):
        headers = dict(self.headers)
        for k, v in (kw.get("headers") or {}).items():
            headers[k] = v
        data = kw.get("data")
        params = kw.get("params")
        if params:
            from urllib.parse import urlencode
            url = url + ("&" if "?" in url else "?") + urlencode(params)
        if data is not None and not isinstance(data, (bytes, str)):
            import json as _j
            data = _j.dumps(data).encode("utf-8")
            headers.setdefault("Content-Type", "application/json; charset=utf-8")
        if isinstance(data, str):
            data = data.encode("utf-8")
        req = _u_req.Request(url, data=data, headers=headers, method=method)
        try:
            r = _u_req.urlopen(req, timeout=kw.get("timeout", 15), context=_ssl._create_unverified_context())
            return _Resp(r.geturl(), r.read(), r.getcode(), dict(r.headers.items()))
        except _u_err.HTTPError as e:
            return _Resp(url, e.read(), e.code, dict(e.headers.items()) if e.headers else {})
        except Exception:
            return _Resp(url, b"", 0, {})
    def get(self, url, **kw):
        return self._do("GET", url, **kw)
    def post(self, url, **kw):
        return self._do("POST", url, **kw)

class requests(object):
    Session = _Session
    @staticmethod
    def get(url, **kw):
        return _Session().get(url, **kw)
    @staticmethod
    def post(url, **kw):
        return _Session().post(url, **kw)

# ---------- etree 兼容（html.parser DOM + xpath 子集） ----------
class _El(object):
    __slots__ = ("tag", "attrs", "children", "parent", "_texts")
    def __init__(self, tag, attrs=None, parent=None):
        self.tag = tag or ""
        self.attrs = dict(attrs or [])
        self.children = []
        self.parent = parent
        self._texts = []
    def get(self, key, default=""):
        return self.attrs.get(key, default)
    def text_content(self):
        out = list(self._texts)
        for c in self.children:
            if isinstance(c, _El):
                out.append(c.text_content())
            else:
                out.append(str(c))
        return "".join(out)
    def xpath(self, expr, **variables):
        return _xpath(self, expr, **variables)

class _DomParser(_html_parser.HTMLParser):
    VOID = set("img br hr input meta link source area base col embed param track wbr".split())
    def __init__(self):
        _html_parser.HTMLParser.__init__(self, convert_charrefs=True)
        self.root = _El("#document")
        self.stack = [self.root]
    def handle_starttag(self, tag, attrs):
        n = _El(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(n)
        if tag not in self.VOID:
            self.stack.append(n)
    def handle_startendtag(self, tag, attrs):
        n = _El(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(n)
    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break
    def handle_data(self, data):
        self.stack[-1]._texts.append(data)

class _Tree(object):
    def __init__(self, root):
        self._root = root
    def xpath(self, expr, **variables):
        return _xpath(self._root, expr, **variables)

def _HTML(text):
    p = _DomParser()
    try:
        p.feed(text or "")
        p.close()
    except Exception:
        pass
    return _Tree(p.root)

class etree(object):
    HTML = staticmethod(_HTML)

# ---------- xpath 子集 ----------
def _split_top(s, sep):
    out, depth, quote, buf, i = [], 0, None, [], 0
    while i < len(s):
        c = s[i]
        if quote:
            buf.append(c)
            if c == quote:
                quote = None
            i += 1
            continue
        if c in ('"', "'"):
            quote = c
            buf.append(c)
            i += 1
            continue
        if c == "(":
            depth += 1
            buf.append(c)
            i += 1
            continue
        if c == ")":
            depth -= 1
            buf.append(c)
            i += 1
            continue
        if depth == 0 and s.startswith(sep, i):
            out.append("".join(buf))
            buf = []
            i += len(sep)
            continue
        buf.append(c)
        i += 1
    out.append("".join(buf))
    return out

def _eval_val(el, expr, variables):
    expr = (expr or "").strip()
    if expr.startswith("$"):
        return str(variables.get(expr[1:], ""))
    if len(expr) >= 2 and expr[0] in ('"', "'") and expr[-1] == expr[0]:
        return expr[1:-1]
    if expr.startswith("@"):
        return el.get(expr[1:], "") if isinstance(el, _El) else ""
    if expr in (".", "string(.)", "normalize-space(.)"):
        return " ".join(el.text_content().split()) if isinstance(el, _El) else str(el)
    m = _re.match(r"^normalize-space\((.*)\)$", expr, _re.S)
    if m:
        return " ".join(_eval_val(el, m.group(1), variables).split())
    m = _re.match(r"^concat\((.*)\)$", expr, _re.S)
    if m:
        return "".join(_eval_val(el, a, variables) for a in _split_top(m.group(1), ","))
    m = _re.match(r"^string-length\((.*)\)$", expr, _re.S)
    if m:
        return str(len(_eval_val(el, m.group(1), variables)))
    if _re.match(r"^\d+$", expr):
        return expr
    return expr

def _eval_pred(el, pred, variables):
    pred = (pred or "").strip()
    if not pred:
        return True
    if pred.startswith("(") and pred.endswith(")"):
        return _eval_pred(el, pred[1:-1], variables)
    ors = _split_top(pred, " or ")
    if len(ors) > 1:
        return any(_eval_pred(el, p, variables) for p in ors)
    ands = _split_top(pred, " and ")
    if len(ands) > 1:
        return all(_eval_pred(el, p, variables) for p in ands)
    m = _re.match(r"^contains\((.*)\)$", pred, _re.S)
    if m:
        args = _split_top(m.group(1), ",")
        if len(args) == 2:
            return _eval_val(el, args[1], variables) in _eval_val(el, args[0], variables)
    m = _re.match(r"^starts-with\((.*)\)$", pred, _re.S)
    if m:
        args = _split_top(m.group(1), ",")
        if len(args) == 2:
            return _eval_val(el, args[0], variables).startswith(_eval_val(el, args[1], variables))
    for op in ("!=", "="):
        parts = _split_top(pred, op)
        if len(parts) == 2:
            a, b = _eval_val(el, parts[0], variables), _eval_val(el, parts[1], variables)
            return a != b if op == "!=" else a == b
    if pred.startswith("@"):
        return bool(_eval_val(el, pred, variables))
    if pred.startswith("normalize-space(") or pred.startswith("string-length("):
        return bool(_eval_val(el, pred, variables))
    return False

def _axis_nodes(node, axis, name):
    def match(n):
        return name in ("*", "node()") or n.tag == name
    if axis == "self":
        return [node] if match(node) else []
    if axis == "child":
        return [c for c in node.children if isinstance(c, _El) and match(c)]
    if axis in ("descendant", "descendant-or-self"):
        out = [node] if (axis == "descendant-or-self" and match(node)) else []
        def walk(n):
            for c in n.children:
                if isinstance(c, _El):
                    if match(c):
                        out.append(c)
                    walk(c)
        walk(node)
        return out
    if axis == "ancestor":
        out, p = [], node.parent
        while p is not None:
            if match(p):
                out.append(p)
            p = p.parent
        return out
    return []

def _parse_steps(expr):
    steps, i = [], 0
    if expr.startswith(".//"):
        steps.append(("descendant-or-self", "*", []))
        i = 3
    elif expr.startswith("//"):
        steps.append(("descendant-or-self", "*", []))
        i = 2
    elif expr.startswith("./"):
        i = 2
    elif expr.startswith("/"):
        i = 1
    while i < len(expr):
        if expr[i] == "/":
            i += 1
            continue
        axis = "child"
        m = _re.match(r"(descendant-or-self|descendant|ancestor|child|self)::", expr[i:])
        if m:
            axis = m.group(1)
            i += m.end()
        m = _re.match(r"([\w*]+)", expr[i:])
        if not m:
            break
        name = m.group(1)
        i += m.end()
        preds = []
        while i < len(expr) and expr[i] == "[":
            depth, j, buf = 0, i, []
            while j < len(expr):
                if expr[j] == "[":
                    depth += 1
                elif expr[j] == "]":
                    depth -= 1
                    if depth == 0:
                        break
                buf.append(expr[j])
                j += 1
            preds.append("".join(buf)[1:])
            i = j + 1
        steps.append((axis, name, preds))
    return steps

def _xpath(node, expr, **variables):
    expr = (expr or "").strip()
    if not expr:
        return []
    parts = _split_top(expr, " | ")
    if len(parts) > 1:
        out = []
        for p in parts:
            out.extend(_xpath(node, p, **variables))
        return out
    m = _re.match(r"^(.*)/@([\w-]+)$", expr, _re.S)
    if m:
        return [n.get(m.group(2)) for n in _xpath(node, m.group(1), **variables) if isinstance(n, _El)]
    m = _re.match(r"^(.*)/text\(\)$", expr, _re.S)
    if m:
        out = []
        for n in _xpath(node, m.group(1), **variables):
            if isinstance(n, _El):
                out.extend(n._texts)
            else:
                out.append(str(n))
        return out
    cur = [node]
    for axis, name, preds in _parse_steps(expr):
        nxt = []
        for c in cur:
            if isinstance(c, str):
                continue
            for n in _axis_nodes(c, axis, name):
                if all(_eval_pred(n, p, variables) for p in preds):
                    nxt.append(n)
        cur = nxt
    return cur
import base64
import json
import re
from urllib.parse import urljoin, urlparse, quote, unquote
from base.spider import Spider

class Spider(Spider):
    def getName(self): return "奈飞工厂"
    def init(self, extend=""):
        self.name = "奈飞工厂"
        self.host = "https://www.netflixgc.com"
        self.cat_url = "/vodtype/{id}/page/{page}.html"
        self.detail_url = "/voddetail/{vid}.html"
        self.line_mode = ""
        self.play_mode = "json"
        self.search_url = "/vodsearch/-------------.html?wd={key}&page={page}"
        self.det_name_sel = ".slide-info-title"
        self.item_sel = ".public-list-div"
        self.title_sel = ".public-list-exp"
        self.pic_sel = "img"
        self.link_sel = "a.public-list-exp"
        self.item_sel2 = ".vod-detail"
        self.title_sel2 = ".slide-info-title"
        self.pic_sel2 = "img"
        self.link_sel2 = "div.flex > div.detail-info > a"
        self.headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Referer": self.host + "/"}
        self.categories = [{"type_id": "1", "type_name": "电影"}, {"type_id": "2", "type_name": "连续剧"}, {"type_id": "24", "type_name": "纪录片"}, {"type_id": "3", "type_name": "漫剧"}, {"type_id": "23", "type_name": "综艺"}, {"type_id": "57", "type_name": "直播"}]
        self.session = requests.Session(); self.session.headers.update(self.headers)
    def _get(self, url):
        try:
            self.cf_blocked = False
            r = self.session.get(url, headers=self.headers, timeout=15, verify=False, proxies=self.session.proxies or None)
            # 站点可能只拦电脑 UA（返回 Cloudflare 挑战页/403），自动换手机 UA 重试
            if r.status_code in (403, 405, 429, 503) or "just a moment" in r.text[:4000].lower() or "cf-browser-verification" in r.text[:4000].lower():
                h = {**self.headers, "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"}
                r = self.session.get(url, headers=h, timeout=15, verify=False, proxies=self.session.proxies or None)
            # 换 UA 后仍是挑战页 → 标记（列表为空时给出诊断条目）
            if r.status_code in (403, 405, 429, 503) or "just a moment" in r.text[:4000].lower() or "cf-browser-verification" in r.text[:4000].lower():
                self.cf_blocked = True
            r.encoding = r.apparent_encoding or "utf-8"; return r.text
        except Exception: return ""
    def _fix(self, url): return urljoin(self.host + "/", url or "")
    def _is_media(self, url): return urlparse(url).scheme in ("http", "https") and bool(re.search(r"\.(?:m3u8|mp4)(?:$|[?#])", urlparse(url).path, re.I))
    def _probe_media(self, url):
        if not self._is_media(url): return ""
        try:
            r = self.session.get(url, headers={**self.headers, "Range": "bytes=0-4095"}, timeout=15, verify=False, stream=True, proxies=self.session.proxies or None); data = next(r.iter_content(4096), b""); ctype = r.headers.get("Content-Type", "").lower(); final = r.url
            if not r.ok: return ""
            if re.search(r"\.m3u8(?:$|[?#])", urlparse(final).path, re.I): return final if b"#EXTM3U" in data else ""
            return final if "video/" in ctype or data[4:12].find(b"ftyp") >= 0 else ""
        except Exception: return ""
    def _decode_url(self, value):
        # MacCMS 播放地址常加密（player_aaaa.url）：base64 → percent 编码多层嵌套；
        # 解不出或解出的不是地址时保持原样，不误伤明文 URL
        v = (value or "").strip(); orig = v
        for _ in range(4):
            if re.fullmatch(r"[A-Za-z0-9+/]{16,}={0,2}", v or ""):
                try: s = base64.b64decode(v + "=" * (-len(v) % 4)).decode("utf-8", "ignore").strip()
                except Exception: s = ""
                if not s or not re.match(r"^(?:https?:)?//|^/|%[0-9A-Fa-f]{2}|m3u8|mp4", s, re.I): break
                v = s
            elif "%" in v and not re.match(r"^https?:", v, re.I) and re.fullmatch(r"[A-Za-z0-9%+/=._?&#:~-]+", v):
                try: s = unquote(v)
                except Exception: s = ""
                if not s or s == v: break
                v = s
            else: break
        return v if v != orig else (value or "")
    def _resolve_media(self, url, depth=0):
        url = self._fix(url)
        if self._is_media(url): return self._probe_media(url) or url
        if depth > 3: return ""
        body = self._get(url).replace("\/", "/")
        m = re.search(r'player_(?:aaaa|data|json|url|config)\s*=\s*\{', body)
        if m:
            try:
                value = json.JSONDecoder().raw_decode(body, m.end() - 1)[0].get("url", "")
                if value: return self._resolve_media(urljoin(url, self._decode_url(value)), depth + 1)
            except Exception: pass
        m = re.search(r'(?:var\s+now|var\s+playurl)\s*=\s*["\']([^"\']+)', body)
        if m: return self._resolve_media(urljoin(url, m.group(1).replace("&amp;", "&")), depth + 1)
        m = re.search(r'(?:const|var)\s+url\s*=\s*["\']([^"\']+\.(?:m3u8|mp4)[^"\']*)', body, re.I)
        if m: return self._resolve_media(urljoin(url, m.group(1).replace("&amp;", "&")), depth + 1)
        frame = re.search(r'<iframe[^>]+src=["\']([^"\']+)', body, re.I)
        if frame: return self._resolve_media(urljoin(url, frame.group(1)), depth + 1)
        scopes = re.findall(r'<(?:script|video|source)[^>]*>.*?</(?:script|video|source)>|<(?:video|source)[^>]*>', body, re.I | re.S)
        haystack = "\n".join(scopes) if scopes else body
        candidates = re.findall(r'https?://[^"\'<>\s]+\.(?:m3u8|mp4)[^"\'<>\s]*', haystack, re.I)
        bad = re.compile(r'(?:^|[/_.-])(ad|ads|advert|preview|trailer|recommend|demo|sample)(?:[/_.-]|$)', re.I)
        candidates = list(dict.fromkeys(x.replace("&amp;", "&") for x in candidates if not bad.search(urlparse(x).path)))
        tokens = re.findall(r'[A-Za-z0-9]{4,}', urlparse(url).path + "?" + urlparse(url).query)
        current_ids = [x for x in tokens if any(c.isdigit() for c in x) and x.lower() not in ("html", "m3u8", "index")]
        candidates.sort(key=lambda x: (not any(i in x for i in current_ids), len(x)))
        return self._resolve_media(candidates[0], depth + 1) if candidates else url
    def _text(self, node): return " ".join("".join(node.xpath(".//text()")).split()) if node is not None else ""
    def _pagecount(self, html, pg):
        tree = etree.HTML(html or ""); nums = []
        if tree is None: return pg
        nodes = tree.xpath('//*[contains(@class,"page") or contains(@class,"pagination") or contains(@class,"pager")]//a')
        for a in nodes:
            href = a.get("href", ""); text = "".join(a.xpath(".//text()")).strip()
            m = re.search(r"(?:[?&]page=|/page/)(\d+)", href, re.I)
            if m: nums.append(int(m.group(1)))
            elif text.isdigit(): nums.append(int(text))
        nxt = tree.xpath('//a[@rel="next" or contains(@class,"next") or contains(normalize-space(.),"下一页")]')
        return max(nums + [pg + 1 if nxt else pg])
    def _lines(self, tree):
        fs = []; us = []
        order = [self.line_mode] if self.line_mode in ("anthology", "panel", "tab", "sid") else []
        order += [m for m in ("anthology", "panel", "tab", "sid") if m not in order]
        for mode in order:
            if mode == "anthology":
                # 资源列表结构（shoutu 类模板）：tab 纯文字、面板按顺序与 tab 一一对应
                tabs = tree.xpath('//div[contains(@class,"anthology-tab")]//a')
                boxes = tree.xpath('//div[contains(@class,"anthology-list-box")]')
                for i, box in enumerate(boxes):
                    links = [self._text(a) + "$" + self._fix(a.get("href"))
                             for a in box.xpath('.//a[@href]') if a.get("href")]
                    if links:
                        name = self._text(tabs[i]).strip() if i < len(tabs) else ""
                        fs.append(name or ("线路%d" % (len(fs) + 1)))
                        us.append("#".join(links))
            elif mode == "panel":
                for panel in tree.xpath('//div[contains(@class,"panel")]') or tree.xpath('//div[contains(@class,"playlist")]'):
                    # 含 tab-pane 的容器是整块线路区（会把所有线路混成一组），交给 tab 模式按锚点分组
                    if panel.xpath('.//div[contains(@class,"tab-pane")]'): continue
                    opt = panel.xpath('.//a[contains(@class,"option")]'); source = (opt[0].get("title") or self._text(opt[0])) if opt else f"线路{len(fs)+1}"
                    eps = panel.xpath('.//ul[contains(@class,"playlistlink")]//a') or panel.xpath('.//ul//a[contains(@href,"play/") or contains(@href,"/video/")]')
                    links = [self._text(a) + "$" + self._fix(a.get("href")) for a in eps if a.get("href")]
                    if links: fs.append(source); us.append("#".join(links))
            elif mode == "tab":
                for t in tree.xpath('//a[starts-with(@href,"#") and string-length(normalize-space(.))>0 and string-length(normalize-space(.))<12]'):
                    panes = tree.xpath('//*[@id=$x]', x=(t.get("href") or "#")[1:])
                    items = [self._text(a) + "$" + self._fix(a.get("href")) for a in (panes[0].xpath('.//a[contains(@href,"play/") or contains(@href,"/video/")]') if panes else []) if a.get("href") and self._text(a)]
                    if items: fs.append(self._text(t) or f"线路{len(fs)+1}"); us.append("#".join(items))
            else:
                groups = {}; sids = []; seen = set()
                # MacCMS 播放链接：/vodplay/{id}-{sid}-{nid}.html、/index.php/vod/play/id/{id}/sid/{sid}/nid/{nid}.html、
                # /play/{id}-{sid}-{nid}.html、/video/{sid}.html 等；按 sid 分组为多条线路
                cand = tree.xpath('//a[contains(@href,"play/") or contains(@href,"/video/") or contains(@href,"vodplay/")]')
                for a in cand:
                    href = a.get("href") or ""; txt = self._text(a).strip()
                    if not href or href in seen: continue
                    seen.add(href); m = re.search(r"sid/(\d+)", href)
                    if not m:
                        m = re.search(r"/(?:vod)?play/\d+-(\d+)-\d+", href)
                    sid = m.group(1) if m else "1"
                    if not txt:
                        txt = "第%d集" % (len(groups.get(sid, [])) + 1)
                    if sid not in groups: groups[sid] = []; sids.append(sid)
                    groups[sid].append(txt + "$" + self._fix(href))
                for sid in sids:
                    if groups[sid]: fs.append(f"线路{len(fs)+1}"); us.append("#".join(groups[sid]))
            if fs: break
        return fs, us

    def _step_xpath(self, tok):
        # 简单选择器片段：tag / .cls / #id / [attr] / [attr=v] 可组合
        m = re.match(r"^([A-Za-z][\w-]*|\*)?", tok)
        tag = (m.group(1) or "") if m else ""
        rest = tok[len(tag):] if tag else tok
        conds = []
        while rest:
            if rest[0] == ".":
                m = re.match(r"^\.([\w-]+)", rest)
                if not m:
                    break
                conds.append("contains(concat(' ', normalize-space(@class), ' '), ' %s ')" % m.group(1))
                rest = rest[m.end():]
            elif rest[0] == "#":
                m = re.match(r"^#([\w-]+)", rest)
                if not m:
                    break
                conds.append("@id='%s'" % m.group(1))
                rest = rest[m.end():]
            elif rest[0] == "[":
                m = re.match(r"^\[([\w-]+)(?:([~|^$*]?=)\"?([^\]\"]*)\"?)?\]", rest)
                if not m:
                    break
                attr, op, val = m.group(1), m.group(2), m.group(3)
                if op == "=":
                    conds.append("@%s='%s'" % (attr, val))
                elif op:
                    conds.append("contains(@%s, '%s')" % (attr, val))
                else:
                    conds.append("@%s" % attr)
                rest = rest[m.end():]
            else:
                break
        name = tag if tag and tag != "*" else ""
        if conds:
            return (name or "*") + "[" + " and ".join(conds) + "]"
        return name or "*"

    def _css_to_xpath(self, sel):
        # 迷你 CSS → XPath（后代/子代/逗号分组），不依赖 cssselect 包
        groups = []
        for chunk in str(sel).split(","):
            chunk = " ".join(chunk.split())
            if not chunk:
                continue
            path = ""
            pending = ""
            for tok in chunk.split():
                if tok == ">":
                    pending = "child::"
                    continue
                step = self._step_xpath(tok)
                if not path:
                    path = "descendant-or-self::" + step
                else:
                    path += "/" + (pending or "descendant::") + step
                pending = ""
            if path:
                groups.append(path)
        if not groups:
            raise ValueError("empty css selector")
        return " | ".join(groups)

    def _sel(self, root, sel):
        if not sel or root is None:
            return []
        try:
            return root.xpath(self._css_to_xpath(sel))
        except Exception:
            return []

    def _one(self, root, sel):
        els = self._sel(root, sel)
        return els[0] if els else None

    def _attr(self, el, *names):
        if el is None:
            return ""
        for n in names:
            v = el.get(n)
            if v:
                return v.strip()
        return ""


    def _list_sel(self, html, item_sel, link_sel, title_sel, pic_sel):
        tree = etree.HTML(html or "")
        out = []
        seen = set()
        if not item_sel:
            return out
        for row in self._sel(tree, item_sel):
            try:
                a = self._one(row, link_sel) if link_sel else row
                if a is None:
                    continue
                href = self._attr(a, "href")
                name = ""
                tel = self._one(row, title_sel) if title_sel else None
                if tel is not None:
                    # 标题元素的 title 属性通常是真实片名（文本可能是「更新HD」角标）
                    name = (self._attr(tel, "title") or self._text(tel)).strip()
                if not name:
                    name = self._text(a).strip() or self._attr(a, "title")
                if not name:
                    # 纯图片卡片：标题在 img[alt]
                    img0 = a.xpath(".//img[@alt]")[0] if a is not None else None
                    if img0 is None and row is not None:
                        imgs = row.xpath(".//img[@alt]")
                        img0 = imgs[0] if imgs else None
                    name = (img0.get("alt") or "").strip() if img0 is not None else ""
                if not href or not name or href.startswith("#") or href.startswith("javascript"):
                    continue
                pic = ""
                if pic_sel:
                    pic = self._attr(self._one(row, pic_sel),
                                     "data-src", "data-original", "data-background",
                                     "content", "src", "href")
                remark = self._text(self._one(row, ".note, .remarks, .tag, .tips")).strip()
                key = href.split("#")[0]
                if key in seen:
                    continue
                seen.add(key)
                m2 = re.search(r"(?:index|detail)?(\d+)\.html", href) or re.search(r"/(\d+)/?$", href)
                out.append({"vod_id": (m2.group(1) if m2 else href), "vod_name": name,
                            "vod_pic": self._fix(pic), "vod_remarks": remark})
            except Exception:
                continue
        return out

    def _list(self, html):
        out = self._list_sel(html, self.item_sel, self.link_sel,
                             self.title_sel, self.pic_sel)
        if not out and getattr(self, "item_sel2", ""):
            out = self._list_sel(html, self.item_sel2, getattr(self, "link_sel2", ""),
                                 getattr(self, "title_sel2", ""), getattr(self, "pic_sel2", ""))
        if not out and getattr(self, "cf_blocked", False):
            # Cloudflare 挑战页拦截：列表里直接给出诊断条目（真机可见，不用猜卡在哪）
            out = [{"vod_id": self.host + "/",
                    "vod_name": "诊断：请求被 Cloudflare 挑战页拦截（Just a moment），换手机UA仍失败",
                    "vod_pic": "", "vod_remarks": "诊断",
                    "vod_content": "站点开启了 Cloudflare 防护，当前网络无法通过人机验证。"
                                   "可稍后重试、更换网络，或改用「Cloudflare 挑战站」模板（带指纹回退）。"}]
        return out

    def homeContent(self, filter): return {"class": self.categories, "list": self._list(self._get(self.host)), "filters": {}}
    def homeVideoContent(self): return {"list": self._list(self._get(self.host))}
    def categoryContent(self, tid, pg, filter, extend):
        pg = int(pg) if str(pg).isdigit() else 1; html = self._get(self.host + self.cat_url.format(id=tid, page=pg)); items = self._list(html); limit = len(items) or 20; pagecount = self._pagecount(html, pg)
        return {"page": pg, "pagecount": pagecount, "limit": limit, "total": 0, "list": items}
    def detailContent(self, ids):
        out = []
        for vid in ids:
            try:
                tree = etree.HTML(self._get(self.host + self.detail_url.format(vid=vid))); name = ""
                if self.det_name_sel:
                    t0 = self._one(tree, self.det_name_sel)
                    if t0 is not None:
                        name = self._text(t0)
                if not name:
                    name = self._text(tree.xpath("//h1 | //h2")[0]) if tree.xpath("//h1 | //h2") else str(vid)
                pic = self._fix((tree.xpath('//div[contains(@class,"pic")]//img/@data-original') or tree.xpath('//div[contains(@class,"pic")]//img/@data-src') or tree.xpath('//img/@data-original') or tree.xpath('//img/@data-src') or tree.xpath('//meta[@property="og:image"]/@content') or tree.xpath('//*[@data-original]/@data-original') or tree.xpath('//*[@data-src]/@data-src') or tree.xpath('//*[@data-background]/@data-background') or tree.xpath('//div[contains(@class,"pic")]//img/@src') or tree.xpath('//img/@src') or [""])[0])
                fs, us = self._lines(tree)
                out.append({"vod_id": str(vid), "vod_name": name, "vod_pic": pic, "vod_play_from": "$$$".join(fs), "vod_play_url": "$$$".join(us)})
            except Exception: continue
        return {"list": out}
    def searchContent(self, key, quick, pg="1"):
        try: return {"list": self._list(self._get(self.host + self.search_url.format(key=quote(key), page=pg))), "page": int(pg)}
        except Exception: return {"list": [], "page": int(pg)}
    def playerContent(self, flag, id, vipFlags):
        url = self._resolve_media(id)
        return {"parse": 0 if self._is_media(url) else 1, "url": url, "header": json.dumps(self.headers)}


# ===== 公众号 + 类型细化（全局要求）=====
PROMO_TEXT = "\\n\\n━━━━━━━━━━━━━━\\n📢 微信公众号：源力软件汇\\n整理全网影视资源 · 软件工具 · 追剧指南，欢迎关注！\\n━━━━━━━━━━━━━━"
FINE_TYPE_MAP = [["科幻片", ["科幻", "sci-fi", "scifi", "science fiction"]], ["奇幻片", ["奇幻", "魔幻", "fantasy"]], ["战争片", ["战争", "war"]], ["犯罪片", ["犯罪", "crime", "警匪"]], ["武侠片", ["武侠", "wuxia", "武打"]], ["历史片", ["历史", "history"]], ["文艺片", ["文艺", "艺术", "文艺片"]], ["动作片", ["动作", "action"]], ["喜剧片", ["喜剧", "comedy"]], ["爱情片", ["爱情", "romance", "恋爱"]], ["恐怖片", ["恐怖", "惊悚", "horror"]], ["悬疑片", ["悬疑", "推理", "mystery", "suspense"]], ["纪录片", ["纪录", "documentary"]], ["动画片", ["动画", "动漫", "anime", "cartoon"]], ["古装", ["古装", "costume"]], ["都市", ["都市", "urban", "city"]], ["谍战", ["谍战", "spy"]], ["家庭", ["家庭", "family", "亲情"]], ["仙侠", ["仙侠", "修仙"]], ["军旅", ["军旅", "军事", "military"]]]


# ===== 全局增强：简介注入公众号「源力软件汇」+ 影视类型细化 =====
def _refine_type(raw, name=""):
    s = ((raw or "") + " " + (name or "")).lower()
    for fine, keys in FINE_TYPE_MAP:
        for k in keys:
            if k in s:
                return fine
    return "剧情片"

def _with_promo(content):
    import re as _re
    c = _re.sub(r"<[^>]+>", "", str(content or "")).strip()
    return (c + "\n\n" if c else "") + PROMO_TEXT

try:
    _origin_detail = Spider.detailContent
    def _ikan_detail(self, ids):
        r = _origin_detail(self, ids) or {}
        for v in r.get("list") or []:
            if not isinstance(v, dict):
                continue
            v["vod_content"] = _with_promo(v.get("vod_content") or v.get("content") or "")
            v["type"] = _refine_type(v.get("type") or v.get("vod_class") or v.get("type_name") or "", v.get("vod_name") or "")
        return r
    Spider.detailContent = _ikan_detail
except Exception:
    pass
