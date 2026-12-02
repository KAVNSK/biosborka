import argparse,json
from pathlib import Path
from cspe.pipeline import CSPEPipeline

def main():
    p=argparse.ArgumentParser(description='CSPE conservative File-to-Markush MVP')
    p.add_argument('--input',required=True);p.add_argument('--output',required=True);p.add_argument('--threshold',type=float,default=.5);p.add_argument('--ocsr-config',help='JSON file with explicit worker interpreter/checkpoint paths')
    a=p.parse_args();cfg=json.loads(Path(a.ocsr_config).read_text()) if a.ocsr_config else None
    print(json.dumps(CSPEPipeline(a.threshold,cfg).run(a.input,a.output),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
