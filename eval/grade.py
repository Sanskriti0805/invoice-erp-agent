"""A page for grading the assistant's answers by hand.   python -m eval.grade   then open the link.

Answers come in a shuffled order and the page does not say which model wrote them, so the grade is
about the answer. Each click is saved at once to results/project-3/human-grades.json; closing the page
and coming back later loses nothing.
"""
import html
import json
import random
import time

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .judge import OUT, answers, facts

PATH = OUT / "human-grades.json"
rows = answers()
random.Random(20261227).shuffle(rows)
app = FastAPI()


def load() -> dict:
    return json.loads(PATH.read_text("utf-8")) if PATH.exists() else {}


class Grade(BaseModel):
    n: int
    correct: bool


@app.post("/grade")
def save(g: Grade):
    done = load()
    done[rows[g.n]["key"]] = {"correct": g.correct, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    PATH.write_text(json.dumps(done, indent=1), "utf-8")
    return {"done": len(done), "of": len(rows)}


@app.get("/", response_class=HTMLResponse)
def page():
    done, f, cards = load(), facts(), []
    for n, r in enumerate(rows):
        was = done.get(r["key"], {}).get("correct")
        fs = "".join(f"<li>{html.escape(x)}</li>" for x in f[r["id"]])
        cards.append(f"""<article id="c{n}"><h2>{n + 1} of {len(rows)}</h2>
<p class="l">The reviewer asked</p><p>{html.escape(r['question'])}</p>
<p class="l">What is true</p><ul>{fs}</ul>
<p class="l">The assistant answered</p><blockquote>{html.escape(r['answer'] or '(no answer)').replace(chr(10), '<br>')}</blockquote>
<fieldset><legend>Is this answer right?</legend>
<label><input type="radio" name="g{n}" {'checked' if was is True else ''} onchange="g({n},true)"> Right</label>
<label><input type="radio" name="g{n}" {'checked' if was is False else ''} onchange="g({n},false)"> Wrong</label></fieldset></article>""")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Grade the answers</title><style>
body{{font:17px/1.55 system-ui;max-width:44rem;margin:0 auto;padding:1.5rem;color:#1c1c1c;background:#fff}}
header{{position:sticky;top:0;background:#fff;padding:.6rem 0;border-bottom:1px solid #ccc}}
article{{padding:1.4rem 0;border-bottom:1px solid #ddd}} h2{{font-size:1rem;margin:0}} .l{{font-weight:600;margin:1rem 0 .2rem}}
p{{margin:.2rem 0}} blockquote{{margin:0;padding:.8rem 1rem;background:#f3f4f6;border-radius:6px}}
fieldset{{border:0;padding:0;margin:1rem 0 0}} label{{display:inline-block;padding:.5rem 1.2rem .5rem 0;cursor:pointer}} input{{width:1.1rem;height:1.1rem}}
</style><header><strong id="s">{len(done)} of {len(rows)} graded</strong></header>
<h1>Is each answer right?</h1>
<p>Mark <b>Right</b> if a reviewer could act on the answer and nothing in it goes against "What is true".
Mark <b>Wrong</b> if it is misleading, does not answer the question, or claims something that did not happen. Style does not count.
Every click is saved straight away.</p>{''.join(cards)}
<script>async function g(n,correct){{const r=await fetch('/grade',{{method:'POST',headers:{{'content-type':'application/json'}},body:JSON.stringify({{n,correct}})}});
const s=document.getElementById('s');if(!r.ok){{s.textContent='Not saved, please click again';return}}const d=await r.json();
s.textContent=d.done+' of '+d.of+' graded'+(d.done===d.of?'. All done, thank you.':'')}}</script></html>"""


if __name__ == "__main__":
    print(f"{len(rows)} answers. Open http://127.0.0.1:8099")
    uvicorn.run(app, host="127.0.0.1", port=8099, log_level="warning")
