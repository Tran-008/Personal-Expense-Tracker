"""Copy the web app into ios/src/expensetracker/web so Briefcase packages it with the iOS app."""
import pathlib
import shutil

root = pathlib.Path(__file__).resolve().parent.parent
dest = root / "ios" / "src" / "expensetracker" / "web"
shutil.rmtree(dest, ignore_errors=True)
dest.mkdir(parents=True)
for p in root.glob("*.py"):
    shutil.copy(p, dest / p.name)
for sub in ("templates", "assets"):
    shutil.copytree(root / sub, dest / sub, ignore=shutil.ignore_patterns("__pycache__"))
print("staged", sorted(x.name for x in dest.iterdir()))
