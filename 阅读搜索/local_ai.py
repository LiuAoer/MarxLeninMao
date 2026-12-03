"""Small local, offline Qwen2.5 service for grounded document Q&A."""
from __future__ import annotations
import atexit
import json, os, re, subprocess, threading, time
from pathlib import Path
from urllib import request as urlrequest
from urllib.error import URLError

class LocalAI:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir).resolve(); self.base = self.data_dir / 'local-ai'
        self.model = self.base / 'Qwen2.5-1.5B-Instruct-Q3_K_M.gguf'; self.exe = self.base / 'runtime' / 'llama-server.exe'
        self.port = 8790; self.process = None
        self.api_base = os.environ.get('LOCAL_AI_URL', f'http://127.0.0.1:{self.port}').rstrip('/')
        self.external = bool(os.environ.get('LOCAL_AI_URL'))
        self.lock = threading.Lock()
        self.http = urlrequest.build_opener(urlrequest.ProxyHandler({}))
        atexit.register(self.close)
    @property
    def available(self): return self.model.exists() and self.model.stat().st_size == 924455968 and (self.external or self.exe.exists())
    def health(self):
        try:
            with self.http.open(f'{self.api_base}/health', timeout=.5) as r: return r.status == 200
        except (OSError, URLError): return False
    def start(self):
        if not self.available: return False
        if self.external:
            deadline=time.monotonic()+45
            while time.monotonic()<deadline:
                if self.health(): return True
                time.sleep(.25)
            return False
        if self.health():
            with self.http.open(f'{self.api_base}/v1/models', timeout=2) as r:
                models=json.load(r).get('data',[])
            if not any(x.get('id')=='qwen25-15b-q3-local' for x in models):
                raise RuntimeError('8790 端口被其他服务占用')
            return True
        log=self.base/'server.log'
        if log.exists() and log.stat().st_size > 4*1024*1024: log.replace(self.base/'server.previous.log')
        log_handle = open(log, 'a', encoding='utf-8')
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        try:
            self.process = subprocess.Popen([str(self.exe), '-m', str(self.model), '--host', '127.0.0.1', '--port', str(self.port), '-c', '8192', '-n', '600', '-t', '8', '-tb', '8', '--parallel', '1', '--alias', 'qwen25-15b-q3-local', '--no-webui', '--jinja', '--chat-template-kwargs', '{"enable_thinking":false}'], cwd=str(self.base), stdout=log_handle, stderr=subprocess.STDOUT, creationflags=flags)
        finally:
            log_handle.close()
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            if self.health(): return True
            if self.process.poll() is not None: break
            time.sleep(.25)
        self.close()
        return False
    def ask(self, messages, temperature=0.1, max_tokens=450, response_schema=None):
        if not self.lock.acquire(blocking=False):raise RuntimeError('本地模型正在处理一个问题，请稍后重试')
        try:
            if not self.start(): raise RuntimeError('本地模型启动失败，请查看 data/local-ai/server.log')
            options={'model':'qwen25-15b-q3-local','messages':messages,'temperature':temperature,'max_tokens':max_tokens,'repeat_penalty':1.15,'frequency_penalty':0.25,'stream':False,'chat_template_kwargs':{'enable_thinking':False}}
            if response_schema:
                options['response_format']={'type':'json_schema','json_schema':{'name':'reading_guide','strict':True,'schema':response_schema}}
            payload = json.dumps(options, ensure_ascii=False).encode()
            req = urlrequest.Request(f'{self.api_base}/v1/chat/completions', data=payload, headers={'Content-Type':'application/json'})
            with self.http.open(req, timeout=180) as r: data=json.loads(r.read().decode())
            choice=data['choices'][0]
            text = re.sub(r'<think>.*?</think>', '', choice['message'].get('content') or '', flags=re.S).strip()
            if not text:raise RuntimeError('模型没有生成可用回答，请简化问题或缩小页码范围')
            if choice.get('finish_reason')=='length':text+='\n（回答达到长度上限，请缩小问题范围后再试。）'
            return text
        except (OSError,URLError) as e:raise RuntimeError('本地模型连接失败或超时，请稍后重试') from e
        finally:self.lock.release()
    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:self.process.kill()
        self.process=None
    def info(self):
        p=self.base/'manifest.json'; data=json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
        return {'available':self.available,'running':self.health(),'port':self.port,'model':data.get('model','Qwen2.5-1.5B-Instruct Q3_K_M'),'model_bytes':data.get('model_bytes',0),'installed_bytes':data.get('installed_bytes',0),'license':data.get('model_license','Apache-2.0')}
