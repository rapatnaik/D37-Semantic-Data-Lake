"""Check that main.tex contains exactly the supplied standalone document body."""
from pathlib import Path

folder = Path(__file__).resolve().parent
source = (folder / "semantic_submission.tex").read_bytes()
report = (folder / "main.tex").read_bytes()


def between(data, start, end):
    if data.count(start) != 1 or data.count(end) != 1:
        raise SystemExit("Missing or duplicated section boundary")
    return data.split(start, 1)[1].split(end, 1)[0]


original = between(source, b"\\begin{document}", b"\\end{document}")
embedded = between(report, b"% BEGIN submitted document body\n",
                   b"% END submitted document body")
if original != embedded:
    raise SystemExit("Semantic section differs from the submitted document body")
print(f"Exact match: {len(original)} bytes.")
