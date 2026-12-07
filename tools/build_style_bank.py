#!/usr/bin/env python3
"""Regenerate the production gzip and an optional readable TSV without padding."""
import argparse
import gzip
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from daruv_style_bank import ASSET,HEADER,candidates,clean_key

def build():
    lines=[]
    seen=set()
    size=len(HEADER.encode())
    for phrase,intent,offset in candidates():
        key=clean_key(phrase)
        if key in seen:
            continue
        row=f"{key}\t{intent}\t{offset}\n".encode()
        lines.append(row)
        seen.add(key)
        size+=len(row)
        if size>=20_000_000 and len(seen)>=200_000:
            break
    if len(seen)<200_000 or size<20_000_000:
        raise RuntimeError(f"Too few phrases: {len(seen)} / {size}")
    return HEADER.encode() + b"".join(sorted(lines)),len(seen)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--tsv",type=Path)
    args=cli.parse_args()
    data,count=build()
    ASSET.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
    if args.tsv:
        args.tsv.write_bytes(data)
    print(f"{count} unique rows; {len(data):,} bytes uncompressed; {ASSET.stat().st_size:,} bytes in the repo")
