"""The two words a person reads. What goes to a model is a prompt and what comes back is a response, on the pages, in the commands and in the documents."""
import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OTHER = re.compile(r"(?i)\b(?:un)?answer(?:s|ed|ing)?\b|\bquestions?\b|\brepl(?:y|ies|ied|ying)\b")
FILES = re.compile(r"\b(?:answers\.jsonl|questions\.json|answer_tokens)\b")
MODULES = sorted((ROOT / "src/oiv").rglob("*.py"))
TEMPLATES = sorted((ROOT / "src/oiv/studio/templates").glob("*.html"))
DOCS = [ROOT / "README.md", ROOT / "integrations/opencode/README.md", *sorted((ROOT / "spec").glob("*.md"))]
ASKED_BACK = {"transcript.py", "message.html"}  # there a model puts a question to a person
KEPT = {  # what a report file or the config calls a thing, and what goes to a model as it is
    "evidence.py": {"a question the reference does not hold", "enough of this question"},
    "words.py": {"a question the reference does not hold", "enough of this question"},
    "questions.py": {". Answer with one word."},
    "probe_runs.py": {" does not exist. Put the file back, or fix questions in the config"},
}


def sentences(path: Path) -> list[str]:
    """Every text of a module that holds a space, except what documents the code, what is a pattern and what a model gets to read."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    passed = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node) is not None:
            passed.add(id(node.body[0].value))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("compile", "sub", "search", "match", "fullmatch"):
            passed.update(id(inner) for arg in node.args for inner in ast.walk(arg))
    return [re.sub(r"\bas questions under the source\b", "", node.value) for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in passed
            and " " in node.value.strip() and node.value.count("\n") < 3]


def shown(path: Path) -> str:
    """What a template can put on a page, which is its text, its labels and the texts in its code."""
    text = re.sub(r"\{#.*?#\}", " ", path.read_text(encoding="utf-8"), flags=re.S)
    quoted = [said for code in re.findall(r"\{[{%].*?[%}]\}", text, flags=re.S) for said in re.findall(r'"([^"]*)"', code) if " " in said or said[:1].isupper()]
    text = re.sub(r"\{[{%].*?[%}]\}", " ", text, flags=re.S)
    labels = re.findall(r'\b(?:aria-label|title|alt|placeholder|data-sure)="([^"]*)"', text)
    return "\n".join([re.sub(r"<[^>]*>", " ", text), *labels, *quoted])


@pytest.mark.parametrize("path", MODULES, ids=lambda path: str(path.relative_to(ROOT / "src/oiv")))
def test_a_sentence_of_the_program_says_prompt_and_response(path):
    kept = KEPT.get(path.name, set())
    assert path.name in ASKED_BACK or not [said for said in sentences(path) if said not in kept and OTHER.search(FILES.sub("", said))]


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.name)
def test_a_page_says_prompt_and_response(path):
    assert path.name in ASKED_BACK or not [line.strip() for line in shown(path).splitlines() if OTHER.search(line)]


@pytest.mark.parametrize("path", DOCS, ids=lambda path: str(path.relative_to(ROOT)))
def test_a_document_says_prompt_and_response_and_leaves_names_in_code_as_they_are(path):
    text = re.sub(r"^```.*?^```|`[^`\n]*`|\]\([^)]*\)", " ", path.read_text(encoding="utf-8"), flags=re.S | re.M)
    assert not [line.strip() for line in text.splitlines() if OTHER.search(line)]


def test_the_figures_the_example_config_and_the_plugin_say_prompt_and_response():
    for figure in (ROOT / "docs/figures").glob("*.svg"):
        assert not OTHER.search(re.sub(r"<[^>]*>", " ", figure.read_text(encoding="utf-8")) + "".join(re.findall(r'aria-label="([^"]*)"', figure.read_text(encoding="utf-8")))), figure.name
    comments = [line for line in (ROOT / "config.example.toml").read_text(encoding="utf-8").splitlines() if line.startswith("# ")]
    assert comments and not [line for line in comments if OTHER.search(line)]


def test_the_documents_say_which_names_keep_the_older_words():
    """The files and the code keep their names, so whoever writes a file by hand has to know which word means what."""
    said = {name: " ".join((ROOT / "spec" / name).read_text(encoding="utf-8").split()) for name in ("results.md", "reference.md", "probe-runs.md")}
    assert "`answers` means responses and `questions` means prompts" in said["results.md"] and "`answers` means responses and `questions` means prompts" in said["reference.md"]
    assert "`questions` lists its prompts" in said["probe-runs.md"]
