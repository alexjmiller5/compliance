"""Copy live Voice Memos into the audio-recordings archive with metadata sidecars. Dry run unless --apply; never writes to the Voice Memos container. Library and archive come from the files policy `voice_memos` block. Run on the Mac that holds the library: compliance voice-memos [--apply]."""
import base64
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import UTC, datetime

EPOCH = 978307200

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def main(argv: list[str], settings: dict) -> int:
    if not settings.get("library") or not settings.get("archive"):
        raise SystemExit("Set voice_memos.library and voice_memos.archive in the files policy")
    LIB, ARCH = (os.path.expanduser(settings[key]) for key in ("library", "archive"))
    APPLY = "--apply" in argv
    with tempfile.TemporaryDirectory() as tmp:
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(p := os.path.join(LIB, "CloudRecordings.db" + suffix)):
                shutil.copy2(p, tmp)
        db = sqlite3.connect(os.path.join(tmp, "CloudRecordings.db"))
        db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute("SELECT * FROM ZCLOUDRECORDING ORDER BY ZDATE")]
        db.close()

    deleted = [r for r in rows if r["ZEVICTIONDATE"] is not None]
    live = [r for r in rows if r["ZEVICTIONDATE"] is None]
    m4a = sorted(n for n in os.listdir(LIB) if n.endswith(".m4a"))
    referenced = {os.path.basename(r["ZPATH"] or "") for r in rows}
    print(json.dumps({"rows": len(rows), "deleted": len(deleted), "live": len(live), "m4a_files": len(m4a),
                      "unreferenced_m4a": [n for n in m4a if n not in referenced],
                      "deleted_eviction_dates": sorted({datetime.fromtimestamp(r["ZEVICTIONDATE"] + EPOCH).date().isoformat() for r in deleted})}))

    inventory_path = os.path.join(ARCH, "inventory.json")
    with open(inventory_path) as stream:
        inventory = json.load(stream)
    archived_ids = {e["source_id"] for e in inventory["recordings"]}
    for r in live:
        title = (r["ZENCRYPTEDTITLE"] or r["ZCUSTOMLABEL"] or "Untitled").replace("/", "-")
        day = datetime.fromtimestamp(r["ZDATE"] + EPOCH).date().isoformat()
        source = os.path.join(LIB, r["ZPATH"] or "")
        target = os.path.join(ARCH, f"{day} - {title}.m4a")
        state = "in-inventory" if r["ZUNIQUEID"] in archived_ids else "target-exists" if os.path.exists(target) else "missing-source" if not os.path.isfile(source) else "export"
        print(f"{state}\t{r['ZUNIQUEID']}\t{r['ZPATH']}\t-> {os.path.basename(target)}")
        if not APPLY or state != "export":
            continue
        shutil.copy2(source, target)
        digest = sha(source)
        assert sha(target) == digest, f"hash mismatch {target}"
        record = {k: ({"base64": base64.b64encode(v).decode()} if isinstance(v, bytes) else v) for k, v in r.items()}
        record["date_utc"] = datetime.fromtimestamp(r["ZDATE"] + EPOCH, UTC).isoformat()
        record["file_exists"] = True
        probe = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", source],
                               check=False, capture_output=True, text=True)
        sidecar = {"source": "Apple Voice Memos", "source_record": record,
                   "source_file": {"name": os.path.basename(source), "bytes": os.path.getsize(source), "sha256": digest,
                                   "probe": json.loads(probe.stdout) if probe.returncode == 0 else None}}
        with open(target + ".metadata.json", "w") as f:
            json.dump(sidecar, f, ensure_ascii=False, indent=2)
            f.write("\n")
        inventory["recordings"].append({"source_id": r["ZUNIQUEID"], "title": title, "path": target,
                                        "bytes": os.path.getsize(target), "sha256": digest, "verified": True})
        with open(inventory_path, "w") as f:
            json.dump(inventory, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"exported\t{target}")
    return 0
