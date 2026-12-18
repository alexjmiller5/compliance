from pathlib import Path

import pytest


def test_duplicate_titles_remain_separate_and_locked_notes_are_explicit():
    from compliance.notes import collect

    data = {"accounts": [{"id": "account-1", "name": "Test", "notes": [
        {"id": "note-1", "title": "Same", "locked": False, "folder_name": "Inbox", "modified_at": "2026-01-01"},
        {"id": "note-2", "title": "Same", "locked": True, "folder_name": "Inbox", "modified_at": "2026-01-01"},
        {"id": "note-3", "title": "Deleted", "locked": False, "folder_name": "Recently Deleted"},
    ]}], "errors": []}
    result = collect({"deleted_folder_names": ["Recently Deleted"]}, inventory=data)
    assert {x["object_id"] for x in result["findings"]} == {"note-1", "note-2"}
    assert next(x for x in result["findings"] if x["object_id"] == "note-2")["rule"] == "note.locked"
    assert all(x["requires_decision"] for x in result["findings"])
    assert result["coverage"]["status"] == "complete"


def test_account_error_is_not_an_empty_inbox():
    from compliance.notes import collect

    result = collect({}, inventory={"accounts": [], "errors": [{"account_id": "account-1", "error": "unreadable"}]})
    assert result["coverage"]["status"] == "unavailable"


def test_inventory_never_persists_body_and_unknown_note_state_is_unverified():
    from compliance.notes import collect

    result = collect({}, inventory={"accounts": [{"id": "account-1", "notes": [{"id": "note-1", "title": "Test", "body": "sensitive", "plaintext": "sensitive", "error": "cannot read metadata"}]}], "errors": []})
    assert "sensitive" not in str(result)
    assert result["coverage"]["status"] == "partial"


def test_content_receipt_changes_when_text_or_attachments_change():
    from compliance.notes import check_deletion, content_receipt

    note = {"id": "note-1", "modified_at": "2026-01-01T00:00:00Z", "plaintext": "One thought\nAnother thought", "html": "<div>One thought</div>", "attachments": [], "locked": False}
    receipt = content_receipt(note)
    check_deletion(note, receipt, approved=True)
    for changed in [{**note, "plaintext": "New thought"}, {**note, "attachments": [{"id": "attachment-1"}]}]:
        with pytest.raises(ValueError):
            check_deletion(changed, receipt, approved=True)
    with pytest.raises(ValueError):
        check_deletion(note, receipt, approved=False)
    with pytest.raises(ValueError):
        check_deletion({**note, "locked": True}, receipt, approved=True)



def test_allowed_folders_baseline_and_new_note_decision():
    from compliance.notes import collect

    policy = {"deleted_folder_names": [], "allowed_folders": ["Journal"], "allowed_folder_baseline": "2026-09-15", "allowed_notes": ["n3"]}
    inventory = {"accounts": [{"id": "a", "name": "iCloud", "notes": [
        {"id": "n1", "title": "old", "created_at": "2026-08-01T00:00:00Z", "modified_at": "", "locked": False, "folder_name": "Journal"},
        {"id": "n2", "title": "new", "created_at": "2026-09-16T00:00:00Z", "modified_at": "", "locked": False, "folder_name": "Journal"},
        {"id": "n3", "title": "approved", "created_at": "2026-09-17T00:00:00Z", "modified_at": "", "locked": False, "folder_name": "Journal"},
        {"id": "n4", "title": "inbox", "created_at": "2026-01-01T00:00:00Z", "modified_at": "", "locked": False, "folder_name": "Notes"},
    ]}]}
    result = collect(policy, inventory=inventory)
    assert [(f["rule"], f["object_id"]) for f in result["findings"]] == [("note.new_in_allowed_folder", "n2"), ("note.present", "n4")]
    assert len(result["items"]) == 4


def test_note_already_in_recently_deleted_is_never_deleted_again():
    from compliance.notes import check_deletion, content_receipt

    note = {"id": "note-1", "modified_at": "2026-01-01T00:00:00Z", "plaintext": "Thought", "html": "<div>Thought</div>",
            "attachments": [], "locked": False, "folder_name": "Recently Deleted"}
    with pytest.raises(ValueError, match="permanent"):
        check_deletion(note, content_receipt(note), approved=True, deleted_folders=["Recently Deleted"])
    check_deletion({**note, "folder_name": "Notes"}, content_receipt(note), approved=True, deleted_folders=["Recently Deleted"])


@pytest.mark.parametrize('title', ['Draft #keep', '#KEEP', 'Draft (#Keep)'])
def test_kept_titles_are_not_triage_findings(title):
    from compliance.notes import collect

    result = collect({}, inventory={'accounts': [{'id': 'a', 'notes': [
        {'id': 'n', 'title': title, 'locked': False, 'folder_name': 'Notes'},
    ]}]})
    assert result['findings'] == []


@pytest.mark.parametrize('action', ['read', 'delete'])
@pytest.mark.parametrize('title,text,protected', [
    ('Draft #KEEP', 'Private draft', True),
    ('Draft', 'Draft\n  #Keep  \nPrivate draft', True),
    ('Draft #keeper', 'Explain the #keep marker', False),
])
def test_native_bridge_withholds_kept_content_and_refuses_mutation(action, title, text, protected):
    import json
    import subprocess

    script = Path(__file__).parents[1] / 'src' / 'compliance' / 'notes.jxa'
    # Only the native application boundary is synthetic; run the actual bridge.
    harness = r'''
const fs = require('fs'), vm = require('vm');
const [path, action, title, text] = process.argv.slice(1);
let deleted = false;
const date = new Date('2026-01-01T00:00:00Z');
const note = {id:()=> 'n', name:()=>title, passwordProtected:()=>false,
  modificationDate:()=>date, creationDate:()=>date, plaintext:()=>text,
  body:()=>'<div>Private draft</div>',
  attachments:{id:()=>[], name:()=>[], url:()=>[]}};
const notes = {byId:()=>note, id:()=>deleted ? [] : ['n']};
const app = {notes, folders:()=>[], delete:()=>{deleted=true;}};
const context = {Application:()=>app};
vm.createContext(context); vm.runInContext(fs.readFileSync(path,'utf8'),context);
try {
  const output = context.run([action, JSON.stringify({id:'n', approved:true,
    modified_at:date.toISOString(), deleted_folders:[]})]);
  process.stdout.write(JSON.stringify({output:JSON.parse(output), deleted}));
} catch(error) {process.stdout.write(JSON.stringify({error:String(error), deleted}));}
'''
    result = json.loads(subprocess.check_output(
        ['node', '-e', harness, str(script), action, title, text], text=True))
    if protected:
        assert 'error' in result
        assert 'Private draft' not in json.dumps(result)
        assert result['deleted'] is False
    elif action == 'read':
        assert result['output']['plaintext'] == text
    else:
        assert result['deleted'] is True


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
