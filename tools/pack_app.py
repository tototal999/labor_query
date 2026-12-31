"""把使用者需要的檔案打包成 dist/labor_helper.zip。打包前檢查沒有金鑰和個人資料。"""
import re
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ["LICENSE", "THIRD_PARTY_NOTICES.md", "licenses/taiwan-payroll-LICENSE.txt", "start.bat", "speed.bat", "start.command", "requirements-app.txt", "docs/使用說明.txt", "src/answers_app.py", "src/matcher.py", "src/retire_calc.py",
         "src/answers_web/index.html", "data/answers/answers.json", "db/labor_law.db",
         "models/match50/adapter_config.json", "models/match50/adapter_model.safetensors", "models/match50/match.json", "models/match50/README.md"]
ver = re.search(r'^VERSION = "([\d.]+)"', (ROOT / "src/answers_app.py").read_text(encoding="utf-8"), re.M)[1]
log = re.search(r"^## v([\d.]+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)[1]
assert ver == log, f"版本號不一致：程式 {ver}，CHANGELOG {log}"
BAD = re.compile(rb"[\w.+-]+@(?:gmail|yahoo|hotmail|outlook|icloud)\.[a-z]+|/Users/\w+|[A-Z]:\\Users\\\w+|hf_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AIza[\w-]{30,}|BEGIN [A-Z ]*PRIVATE KEY", re.I)
out = ROOT / "dist/labor_helper.zip"
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for f in FILES:
        data = (ROOT / f).read_bytes()
        hit = BAD.search(data) if not f.endswith(".safetensors") else None
        assert not hit, (f, hit)
        info = zipfile.ZipInfo("labor_helper/" + f.removeprefix("docs/"), (*date.today().timetuple()[:3], 0, 0, 0))
        info.external_attr = (0o755 if f.endswith(".command") else 0o644) << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, data)
print(f"v{ver}", out, f"{out.stat().st_size / 1e6:.1f} MB", len(FILES), "個檔案，沒有金鑰和個人資料")
