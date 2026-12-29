"""Validate scenario and optionally delivery data. Python 3.11+, standard library. Never writes."""
import json
import re
import sys
from pathlib import Path

def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result

def validate(data):
    errors = []
    def fail(path, message):
        errors.append(f"{path}: {message}")
    def text_field(obj, key, path):
        value = obj.get(key)
        if not isinstance(value, str) or not value.strip():
            fail(f"{path}.{key}", "expected non-empty string")
            return None
        return value
    if not isinstance(data, dict):
        return ["root: expected object"]
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        fail("schema_version", "expected integer 1")
    for key in ("run_id", "version", "title", "context", "instruction"):
        text_field(data, key, "root")
    if isinstance(data.get("run_id"), str) and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", data["run_id"]):
        fail("run_id", "use lowercase letters, digits and hyphens")
    email = data.get("email")
    if not isinstance(email, dict):
        fail("email", "expected object")
        email = {}
    for key in ("sender_name", "sender_address", "recipient", "subject"):
        text_field(email, key, "email")
    blocks = email.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        fail("email.blocks", "expected non-empty array")
        blocks = []
    block_map = {}
    for i, block in enumerate(blocks):
        path = f"email.blocks[{i}]"
        if not isinstance(block, dict):
            fail(path, "expected object")
            continue
        ident = text_field(block, "id", path)
        text_field(block, "text", path)
        if ident is not None:
            if ident in block_map:
                fail(path, "duplicate block id")
            block_map[ident] = block
        if block.get("kind") not in ("paragraph", "link", "signature"):
            fail(path, "invalid kind")
        if "fragment_id" not in block:
            fail(path, "missing fragment_id (string or null)")
        elif block["fragment_id"] is not None and (not isinstance(block["fragment_id"], str) or not block["fragment_id"]):
            fail(path, "fragment_id must be non-empty string or null")
    fragments = data.get("fragments")
    if not isinstance(fragments, list):
        fail("fragments", "expected array")
        fragments = []
    if len(fragments) != 7:
        fail("fragments", "expected 7 fragments")
    fragment_map = {}
    used_locations = set()
    for i, frag in enumerate(fragments):
        path = f"fragments[{i}]"
        if not isinstance(frag, dict):
            fail(path, "expected object")
            continue
        ident = text_field(frag, "id", path)
        if ident is not None:
            if ident in fragment_map:
                fail(path, "duplicate fragment id")
            fragment_map[ident] = frag
        for key in ("evidence", "question", "takeaway"):
            text_field(frag, key, path)
        if type(frag.get("target")) is not bool:
            fail(path, "target must be boolean")
        loc = frag.get("location")
        if loc not in ("sender", "subject", "block"):
            fail(path, "invalid location")
        if loc in ("sender", "subject"):
            if loc in used_locations:
                fail(path, "duplicate header location")
            used_locations.add(loc)
            if "block_id" not in frag or frag["block_id"] is not None:
                fail(path, "header block_id must be null")
        if loc == "block":
            bid = frag.get("block_id")
            if not isinstance(bid, str) or bid not in block_map:
                fail(path, "block_id does not exist")
            elif block_map[bid].get("fragment_id") != ident:
                fail(path, "block link is not reciprocal")
        options = frag.get("options")
        if not isinstance(options, list):
            fail(path, "options must be array")
            options = []
        if len(options) != 3:
            fail(path, "expected 3 options")
        option_ids = set()
        correct_count = 0
        for j, option in enumerate(options):
            opath = f"{path}.options[{j}]"
            if not isinstance(option, dict):
                fail(opath, "expected object")
                continue
            oid = text_field(option, "id", opath)
            if oid is not None:
                if oid in option_ids:
                    fail(opath, "duplicate option id")
                option_ids.add(oid)
            text_field(option, "text", opath)
            text_field(option, "feedback", opath)
            if type(option.get("correct")) is not bool:
                fail(opath, "correct must be boolean")
            elif option["correct"]:
                correct_count += 1
        if correct_count != 1:
            fail(path, "expected exactly one correct option")
    if sum(isinstance(f, dict) and f.get("target") is True for f in fragments) != 4:
        fail("fragments", "expected 4 targets")
    if sum(isinstance(f, dict) and f.get("target") is False for f in fragments) != 3:
        fail("fragments", "expected 3 neutral fragments")
    for bid, block in block_map.items():
        fid = block.get("fragment_id")
        if fid is None:
            continue
        if not isinstance(fid, str) or fid not in fragment_map:
            fail(f"block {bid}", "fragment_id does not exist")
        else:
            frag = fragment_map[fid]
            if frag.get("location") != "block" or frag.get("block_id") != bid:
                fail(f"block {bid}", "fragment link is not reciprocal")
    summary = data.get("summary")
    if not isinstance(summary, dict):
        fail("summary", "expected object")
    else:
        for key in ("intro", "next_action"):
            text_field(summary, key, "summary")
        if "rewritten_email" in summary:
            text_field(summary, "rewritten_email", "summary")
    return errors

def datafile(folder):
    """Read declarative JSON assignments only. Do not execute the exercise."""
    folder = Path(folder)
    page = (folder / "index.html").read_text(encoding="utf-8-sig")
    engine = (folder / "app.js").read_text(encoding="utf-8-sig")
    source = (folder / "exercise-data.js").read_text(encoding="utf-8-sig")
    scripts = re.findall(r"""<script\b[^>]*?\bsrc\s*=\s*['"](?:\./)?([^'"]+)['"]""", page, re.I)
    if not all(s in scripts for s in ("exercise-data.js","app.js")) or scripts.index("exercise-data.js") > scripts.index("app.js"):
        raise ValueError("В index.html подключи exercise-data.js перед app.js")
    values = {}
    decoder = json.JSONDecoder(object_pairs_hook=unique_object)
    for m in re.finditer(r"(?:^|[;\n])\s*window\.(EXERCISE(?:_UI)?)\s*=\s*",source):
        key = m[1]
        if key in values:
            raise ValueError(f"Повторное объявление window.{key}")
        obj, end = decoder.raw_decode(source, m.end())
        if not isinstance(obj,dict) or not re.match(r"\s*(;|$)",source[end:]):
            raise ValueError(f"Ожидается JSON-объект window.{key}")
        values[key] = obj
    if 'EXERCISE' not in values:
        raise ValueError('Нет window.EXERCISE в exercise-data.js')
    if re.search(r'\bEXERCISE_UI\b',engine) and 'EXERCISE_UI' not in values:
        raise ValueError('app.js использует EXERCISE_UI, но в exercise-data.js нет подписей интерфейса')
    ui = values.get('EXERCISE_UI', {})
    if 'EXERCISE_UI' in values:
        labels = ui.get('labels')
        if not isinstance(labels,dict):
            raise ValueError("Нет EXERCISE_UI.labels")
        problems = validate(values['EXERCISE'])
        if problems:
            raise ValueError(problems[0])
        required = [(labels,f['id']) for f in values['EXERCISE']['fragments']]
        required += [(ui,k) for k in ('link','neutral','target')]
        for obj,k in required:
            if not isinstance(obj.get(k),str) or not obj[k].strip():
                raise ValueError(f"Пустая или отсутствующая подпись EXERCISE_UI: {k}")
    return values

def baseline(obj):
    import copy
    v = copy.deepcopy(obj)
    for key in ("run_id","version"):
        v.pop(key,None)
    for f in v['fragments']:
        for o in f['options']:
            if not o['correct']:
                o.pop('feedback',None)
        f['options'].sort(key=lambda x:x['id'])
    return v

def main():
    import argparse
    p=argparse.ArgumentParser(description="Проверка сценария и данных готового упражнения")
    p.add_argument("scenario",type=Path)
    p.add_argument("--build",type=Path,help="Папка сборки с index.html")
    p.add_argument("--previous",type=Path,help="Первая сборка для сравнения в уроке 2")
    args=p.parse_args()
    if args.previous and not args.build:
        p.error("--previous требует --build")
    try:
        data=json.loads(args.scenario.read_text(encoding='utf-8-sig'),object_pairs_hook=unique_object)
        errors=validate(data)
        if errors:
            raise ValueError("\n".join(errors))
        if args.build:
            current=datafile(args.build)
            if current['EXERCISE'] != data:
                raise ValueError("Данные в exercise-data.js отличаются от согласованного JSON")
            if args.previous:
                old=datafile(args.previous)
                problems=validate(old["EXERCISE"])
                if problems:
                    raise ValueError("Первая сборка: "+problems[0])
                if baseline(old['EXERCISE']) != baseline(data):
                    raise ValueError("Изменились данные за пределами разбора неверных ответов")
                if old.get("EXERCISE_UI") != current.get("EXERCISE_UI"):
                    raise ValueError("Исчезли или изменились подписи EXERCISE_UI")
                if not any({o['id']:o['feedback'] for o in a['options']} != {o['id']:o['feedback'] for o in b['options']} for a,b in zip(old["EXERCISE"]['fragments'],data['fragments'])):
                    raise ValueError("Разбор не изменился. Проверь номер сборки и сохранённые правила")
    except (OSError,ValueError,TypeError,KeyError) as exc:
        print(f"FAIL: {exc}")
        return 1
    level="сценарий и данные сборки" if args.build else "только структура сценария"
    print("PASS: "+level+(". Сравнение версий выполнено" if args.previous else "")+". Текст и поведение в браузере проверь отдельно.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
