"""Lossless indexed packer. All TSV bodies remain recoverable byte-for-byte."""
from hashlib import sha256
import argparse
from itertools import islice
from pathlib import Path
import sqlite3
import sys
import zipfile
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from daruv_corpus_reader import split_source

SCHEMA="""
CREATE TABLE stem(id INTEGER PRIMARY KEY, label TEXT UNIQUE NOT NULL);
CREATE TABLE slot(label TEXT PRIMARY KEY, block_id INTEGER NOT NULL, row_position INTEGER NOT NULL) WITHOUT ROWID;
CREATE TABLE payload(stem_id INTEGER NOT NULL, block_id INTEGER NOT NULL, chunk BLOB NOT NULL,
 PRIMARY KEY(stem_id,block_id)) WITHOUT ROWID;
CREATE TABLE sources(file_name TEXT PRIMARY KEY, sha256 TEXT NOT NULL, size INTEGER NOT NULL, header BLOB NOT NULL);
CREATE TABLE reference(file_name TEXT NOT NULL, part INTEGER NOT NULL, chunk BLOB NOT NULL, PRIMARY KEY(file_name,part)) WITHOUT ROWID;
"""
GEN_STEMS=10258

def pack(directory, output, preview=False):
    if output.exists():
        raise FileExistsError(output)
    db=sqlite3.connect(output)
    db.executescript(SCHEMA)
    heads={}
    total=0
    count=0
    for path in sorted(directory.glob("Daruv-10GB-*-of-5.zip")):
        with zipfile.ZipFile(path) as src:
            for filename in src.namelist():
                if not filename.endswith(".tsv"):
                    continue
                stamp=sha256()
                size=0
                with src.open(filename) as lines:
                    if not filename.startswith("Daruv-контекст-"):
                        if preview:
                            continue
                        for seq, chunk in enumerate(iter(lambda:lines.read(1<<20),b"")):
                            db.execute("INSERT INTO reference VALUES(?,?,?)",(filename,seq,zlib.compress(chunk,6)))
                            stamp.update(chunk)
                            size+=len(chunk)
                        header=b""
                    else:
                        part=int(filename.rsplit("-",1)[1][:-4])
                        header=lines.readline()
                        stamp.update(header)
                        size=len(header)
                        pos=0
                        while rows:=list(islice(lines,64)):
                            first = rows[0].split(b"\t",1)[0].decode()
                            stem,first_slot=split_source(first)
                            if stem not in heads:
                                heads[stem]=db.execute("INSERT INTO stem(label) VALUES (?)",(stem,)).lastrowid
                            block_id=part*10_000+pos//GEN_STEMS
                            if pos % GEN_STEMS==0 or preview:
                                slots=[]
                                for j,line in enumerate(rows):
                                    _,slot=split_source(line.split(b"\t",1)[0].decode())
                                    slots.append((slot,block_id,j))
                                db.executemany("INSERT OR IGNORE INTO slot VALUES(?,?,?)",slots)
                            data=b"".join(rows)
                            db.execute("INSERT INTO payload VALUES(?,?,?)",(heads[stem],block_id,zlib.compress(data,6)))
                            stamp.update(data)
                            size+=len(data)
                            count+=len(rows)
                            pos+=1
                            if preview and pos>=1000:
                                break
                    if not preview and size!=src.getinfo(filename).file_size:
                        raise ValueError(f"Short read on {filename}")
                    db.execute("INSERT INTO sources VALUES(?,?,?,?)",(filename,stamp.hexdigest(),size,header))
                    total+=size
        db.commit()
        print(path.name,total,count,flush=True)
        if preview:
            break
    if not preview and (total!=10_000_002_930 or count!=39_313_876):
        db.close()
        raise ValueError("The lossless build did not reproduce the published corpus size and row count")
    db.commit()
    db.close()
    return total,count

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("directory",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--preview",action="store_true")
    args=cli.parse_args()
    print(pack(args.directory,args.output,args.preview))
