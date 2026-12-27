# SPDX-License-Identifier: MIT
"""Local user decisions from stdin. This entry is never exposed through MCP."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import center
import journal


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('operation',choices=['goal_save','task_review','project_resume','project_notes_list','note_decide'])
    op=cli.parse_args().operation
    args=json.load(sys.stdin)
    center.bootstrap()
    if op=='note_decide':
        with center.connect(write=True) as c:
            journal.decide(center,c,args['project'],args['k'],args['decision'])
        out={'decision':args['decision']}
    else:
        out=center.call('user',op,args)
    print(json.dumps(out,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
