# 新增题参考材料来自25份详细规范的MinerU识别结果。按题干使用BM25及TF-IDF余弦检索。
# score、cosine、logit为本批词项检索、余弦及重排统计量，不能与原300题的打分直接比较。
import os,json,sys,hashlib,time,re
from pathlib import Path
def sha(s):return hashlib.sha256(s.encode()).hexdigest()
def main():
 import vllm
 from vllm import LLM,SamplingParams
 arm=sys.argv[1]
 assert arm in ('205','410')
 from vllm.lora.request import LoRARequest
 cfg=json.loads(Path('/adapter/adapter_config.json').read_text())
 fp=hashlib.sha256(Path('/adapter/adapter_model.safetensors').read_bytes()).hexdigest()
 assert cfg['r']==16 and cfg['lora_alpha']==32 and fp==sys.argv[2]
 adapter=LoRARequest('qwen3-lora-'+arm,int(arm),'/adapter')
 print('adapter',arm,fp,flush=True)
 root=Path('/out')
 qs=[json.loads(l)for l in Path('/input/hits.jsonl').read_text().splitlines()]
 common=Path('/input/common.txt').read_text().strip()
 note='检索资料仅供参考，可能不相关或有识别错误。以题目给定的事实和条件为准，只使用相关内容。引用资料时请标编号，如[1]。资料不足时可结合专业知识作答。'
 # 只运行新增题。允许载入独立150题，也允许载入已保留原300题的合并输入。
 wanted={f"REL-{n}"for n in range(301,451)}
 qs=[q for q in qs if q["id"]in wanted]
 if len(qs)!=150 or {q["id"]for q in qs}!=wanted or not all(len(q["hits"])==5 for q in qs):
  raise ValueError("请提供REL-301到REL-450各一条，每题含5个检索片段")
 print('START',arm,vllm.__version__,flush=True)
 llm=LLM(enable_lora=True,max_lora_rank=16,max_loras=1,model='/weights',tokenizer='/tokenizer',dtype='bfloat16',tensor_parallel_size=4,distributed_executor_backend='mp',max_model_len=8192,gpu_memory_utilization=0.68,max_num_seqs=20,enable_prefix_caching=False,enforce_eager=True,generation_config='vllm',seed=42,disable_log_stats=True)
 tok=llm.get_tokenizer()
 engine=llm.llm_engine
 inputs=[]
 for q in qs:
  refs='\n\n'.join(f"[{n}] {Path(x['file']).name} 第{x['page']}页"+('（扫描识别）' if 'ocr' in x['extraction']else '')+'\n'+x['text'] for n,x in enumerate(q['hits'],1))
  user=common+'\n'+note+'\n\n【检索资料】\n'+refs+'\n\n【问题】\n'+q['question']
  chat=tok.apply_chat_template([{'role':'user','content':user}],tokenize=False,add_generation_prompt=True,enable_thinking=False)
  ids=tok.encode(chat,add_special_tokens=False)
  assert chat.count('<|im_start|>')==2 and chat.count('<|im_start|>user')==1 and chat.count(q['question'])==1 and len(ids)<7100
  inputs.append((q,chat,ids))
 print('READY',len(inputs),'max_input',max(len(x[2])for x in inputs),flush=True)
 for rp in [1.,1.1]:
  pending=[x for x in inputs if not (root/(x[0]['id']+'.json')).exists()]
  for b in range(0,len(pending),20):
   batch=pending[b:b+20]
   assert not engine.get_num_unfinished_requests()
   llm.reset_prefix_cache()
   parms=[SamplingParams(temperature=0.,n=1,repetition_penalty=rp,max_tokens=8192-len(ids),stop_token_ids=[151645,151643])for q,chat,ids in batch]
   print('BATCH',arm,batch[0][0]['id'],len(batch),rp,flush=True)
   ts=time.monotonic()
   outs=llm.generate([{'prompt_token_ids':x[2]}for x in batch],parms,lora_request=adapter,use_tqdm=False)
   assert not engine.get_num_unfinished_requests() and len(outs)==len(batch)
   for (q,chat,ids),o in zip(batch,outs):
    it,=o.outputs
    assert o.finished and list(o.prompt_token_ids)==ids
    rec=dict(id=q['id'],worker=arm,adapter_id=int(arm),adapter_sha256=fp,question=q['question'],answer=it.text,prompt_sha256=sha(chat),chunk_ids=[x['chunk_id']for x in q['hits']],history_turns=0,user_messages=1,prefix_caching=False,batch_cache_reset=True,enable_thinking=False,temperature=0,seed=42,max_model_len=8192,prompt_tokens=len(ids),max_tokens=8192-len(ids),answer_tokens=len(it.token_ids),request_id=arm+'-'+str(o.request_id),repetition_penalty=rp,finish_reason=it.finish_reason,vllm=vllm.__version__)
    fail=it.finish_reason!='stop' or not it.text.strip()
    f=root/(q['id']+('.initial' if rp==1. and fail else '.json'))
    tmp=f.with_suffix('.tmp')
    tmp.write_text(json.dumps(rec,ensure_ascii=False));os.replace(tmp,f)
   print('DONE',arm,len(list(root.glob('REL-*.json'))),round(time.monotonic()-ts,2),max(len(o.outputs[0].token_ids)for o in outs),flush=True)
 print('FINISH',len(list(root.glob('REL-*.json'))),flush=True)
if __name__=='__main__':main()
