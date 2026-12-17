"""Command-line entry used by compatibility and packaged generation checks."""
import argparse,json
from pathlib import Path
from .runtime import Runner,configuration

def main():
    parser=argparse.ArgumentParser();parser.add_argument('request',type=Path);parser.add_argument('--workspace',required=True,type=Path)
    parser.add_argument('--models',type=Path);parser.add_argument('--sdk-root',type=Path);args=parser.parse_args()
    result=Runner(configuration(args.models,args.sdk_root),args.workspace).run(json.loads(args.request.read_text(encoding='utf-8')),
        emit=lambda phase,value:print(json.dumps({'phase':phase,'progress':value}),flush=True))
    print(json.dumps(result),flush=True)

if __name__=='__main__':main()
