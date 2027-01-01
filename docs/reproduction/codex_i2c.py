"""Run from the SCH Doctor root. Only the public I2C example is used."""
import hashlib, json, os, re, secrets, shutil, subprocess, sys, tempfile, time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path("src").resolve()))
from sch_doctor.sch_auditor import audit_project
from sch_doctor.sch_fixer import DEFAULT_AUTO_RULES
from sch_doctor.run_agent import run_agent_workflow
from sch_doctor.visual_report import save_report

def write(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)

def event(name, **data):
    print(json.dumps(dict(event=name, **data), ensure_ascii=False), flush=True)

def call(request, out):
    fields = {"request_id":{"type":"string"}, "approved_rules":{"type":"array","items":{"type":"string"}},
              "reason":{"type":"string"}, "manual":{"type":"string"}}
    schema = dict(type="object",properties=fields,required=list(fields),additionalProperties=False)
    prompt = ("你是原理图审查员。只根据下方公开I2C板统计独立判断，不读文件、不调工具。"
              "auto 为工具有安全候选的项，manual 为受阻项，即使同规则也不执行。"
              "REDUNDANT_WIRE_NET 删除已有网络符号承载的冗余文字属性，LABEL_PIN_OVERLAP 移动标签，"
              "COMPONENT_TEXT_OVERLAP 移动位号。执行前后强制格式、网表和DRC门禁。"
              "从 auto 中选择你认可的规则名，可全选、部分或全拒。禁止自动补线、添加NC和变更器件。"
              "原样返回 request_id。reason 和 manual 分别用不超过30个汉字解释决策和人工复核原因。\n"
              + json.dumps(request,ensure_ascii=False))
    (out/"prompt.txt").write_text(prompt,encoding="utf8")
    write(out/"schema.json",schema)
    exe = shutil.which("codex.exe") or shutil.which("codex")
    if not exe:
        raise RuntimeError("Codex CLI unavailable")
    args = ["exec","--ignore-user-config","--ephemeral","--no-read-memories","--no-subagents",
            "--sandbox","read-only","--web-search","disabled","--skip-git-repo-check","--effort","low",
            "--output-schema",str(out/"schema.json"),"-o",str(out/"decision.json"),"-"]
    event("call", args=args[:12], request=request)
    t = time.monotonic()
    with tempfile.TemporaryDirectory() as blank:
        proc = subprocess.run([exe,*args],input=prompt,encoding="utf8",errors="replace",cwd=blank,
                              capture_output=True,timeout=150,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    text = proc.stderr+"\n"+proc.stdout
    if proc.returncode or not (out/"decision.json").is_file():
        for line in text.splitlines():
            if re.search("(?i)error:|unsupported|invalid|limit|failed",line):
                print(line[:200],file=sys.stderr)
        raise RuntimeError("No fresh model response")
    def match(pattern):
        m = re.search(pattern,text,re.I|re.M)
        return m[1].strip() if m else ""
    meta = dict(seconds=round(time.monotonic()-t,2),exit=proc.returncode,
                model=match(r"^model:\s*([\w.-]+)"),provider=match(r"^provider:\s*([\w.-]+)"),
                cli=match(r"^(OpenAI Codex v[\w.-]+)"),tokens=match(r"^tokens used\s+([\d,]+)"))
    write(out/"metadata.json",meta)
    decision = json.loads((out/"decision.json").read_text(encoding="utf8"))
    rules = decision["approved_rules"]
    if (decision["request_id"] != request["request_id"] or not isinstance(rules,list)
            or not all(isinstance(r,str) and r in request["auto"] for r in rules)):
        raise ValueError("Invalid response")
    event("answer",meta=meta,decision=decision)
    return sorted(set(rules))

def digest(root):
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}

def main(src,out):
    if out.is_relative_to(src) or any(p.is_symlink() or p.resolve()!=p.absolute() for p in src.rglob("*")):
        raise ValueError("Invalid source or destination")
    out.mkdir(parents=True,exist_ok=False)
    original = digest(src)
    project = out/"repaired"/src.name
    shutil.copytree(src,project)
    audit = audit_project(project,static_only=True)
    auto = Counter(i["code"] for i in audit["issues"] if i["auto_fixable"] and i["code"] in DEFAULT_AUTO_RULES)
    manual = Counter(i["code"] for i in audit["issues"] if not i["auto_fixable"] and
                     i["code"] in DEFAULT_AUTO_RULES | {"FLAG_WIRE_OVERLAP"})
    request = dict(request_id=secrets.token_hex(5),auto=auto,manual=manual)
    write(out/"request.json",request)
    event("scan",request=request)
    rules = call(request,out)
    if not rules:
        event("declined")
        return
    if digest(project)!=original:
        raise ValueError("Input changed")
    event("gate",rules=rules)
    before = {}
    agent = run_agent_workflow(project,host_rules=rules,apply=True,capture_before=before)
    fix = agent["fix_result"]
    if fix["status"]!="applied":
        raise ValueError(fix.get("reason",fix["status"]))
    after = audit_project(project,export_svg=True)
    actions = Counter(i["rule"] for f in fix["file_results"] for i in f["applied_actions"])
    if set(actions)-set(rules) or digest(src)!=original:
        raise ValueError("Unexpected edits")
    save_report(out,src,before,after,agent,rules)
    result = dict(request_id=request["request_id"],approved=agent["decision"]["approved_rules"],
                  actions=actions,before=before["summary"],after=after["summary"],gate=fix["netlist_gate"],
                  original=original,copy=digest(project))
    write(out/"verified.json",result)
    event("done",result=result)

if __name__=="__main__":
    main(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
