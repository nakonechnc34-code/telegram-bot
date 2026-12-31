"""Hosted fixture public inputs only. No source or real data."""
from pathlib import Path
import importlib.util
import os
import subprocess as sp
import sys
import tarfile
import io

ROOT=Path(__file__).resolve().parents[2]
ARCHIVE="408b20749588421b05079c34875a5da818aff93f"
spec=importlib.util.spec_from_file_location("public",ROOT/"tests/central_entry_source26/entry.py")
public=importlib.util.module_from_spec(spec);spec.loader.exec_module(public)


def main():
    if len(sys.argv)!=2 or os.getenv("GITHUB_ACTIONS")!="true":raise SystemExit("OFF")
    stage=Path(sys.argv[1]);stage.mkdir()
    wheels=stage/"wheels";wheels.mkdir()
    (stage/"requirements.txt").write_text(public.wheelset(wheels,True))
    def extract(ref,paths):
        raw=sp.check_output(["git","-C",str(ROOT),"archive",ref,*paths],env=public.ENV)
        with tarfile.open(fileobj=io.BytesIO(raw)) as ar:
            for m in ar.getmembers():
                p=Path(m.name)
                if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):raise ValueError()
                target=stage/p
                if m.isdir():target.mkdir(parents=True,exist_ok=True)
                else:
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with ar.extractfile(m) as f,target.open("xb") as w:w.write(f.read())
    extract("HEAD",["config.py","db.py","routes","utils","middleware","scripts"])
    extract(ARCHIVE,["deploy/sales_history_pilot_off/legacy_review","deploy/sales_history_pilot_off/offline_operator"])
    pg=stage/"pgctx";pg.mkdir()
    (pg/"Dockerfile").write_text("FROM "+public.BASES["postgres"][0]+"\n"
       "RUN printf '\\nwokkerarchreader:x:10002:11002:fixture:/nonexistent:/usr/sbin/nologin\\nwokkerarchwriter:x:10004:11002:fixture:/nonexistent:/usr/sbin/nologin\\n' >> /etc/passwd\n"
       "COPY hba.conf ident.conf /etc/archive-fixture/\n")
    (pg/"hba.conf").write_text("local sales_archive_groups_fixture wokker_archive_group_writer peer map=archive_write\n"
       "local sales_archive_groups_fixture wokker_archive_group_reader peer map=archive_read\nlocal all postgres peer\nlocal all all reject\nhost all all all reject\n")
    (pg/"ident.conf").write_text("archive_write wokkerarchwriter wokker_archive_group_writer\narchive_read wokkerarchreader wokker_archive_group_reader\n")


if __name__=="__main__":main()
