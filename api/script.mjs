import { timingSafeEqual } from 'node:crypto';
const equal=(a,b)=>{const x=Buffer.from(a||''),y=Buffer.from(b||'');return x.length===y.length&&timingSafeEqual(x,y)};
export default async function handler(req,res){
res.setHeader('Cache-Control','no-store');
if(req.method!=='POST')return res.status(405).json({error:'POST required'});
if(!process.env.APP_ACCESS_TOKEN||!equal(req.headers.authorization,'Bearer '+process.env.APP_ACCESS_TOKEN))return res.status(401).json({error:'Unauthorized'});
const topic=req.body?.topic;
if(typeof topic!=='string'||!topic.trim()||topic.length>500)return res.status(400).json({error:'Topic must contain 1–500 characters'});
if(process.env.ENABLE_AI!=='true')return res.status(503).json({error:'AI disabled until provider quotas and billing are configured'});
const prompt='Write an original 30–60 second vertical video script with hook, narration, shot suggestions, title and caption for this topic: '+topic;
const providers=[];
if(process.env.GEMINI_API_KEY&&process.env.GEMINI_MODEL)providers.push(async()=>{const r=await fetch('https://generativelanguage.googleapis.com/v1beta/models/'+encodeURIComponent(process.env.GEMINI_MODEL)+':generateContent',{method:'POST',headers:{'Content-Type':'application/json','x-goog-api-key':process.env.GEMINI_API_KEY},body:JSON.stringify({contents:[{parts:[{text:prompt}]}],generationConfig:{maxOutputTokens:1024}}),signal:AbortSignal.timeout(20000)});if(!r.ok)throw Error('Provider unavailable');return (await r.json()).candidates?.[0]?.content?.parts?.map(p=>p.text||'').join('')});
if(process.env.GROQ_API_KEY&&process.env.GROQ_MODEL)providers.push(async()=>{const r=await fetch('https://api.groq.com/openai/v1/chat/completions',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+process.env.GROQ_API_KEY},body:JSON.stringify({model:process.env.GROQ_MODEL,messages:[{role:'user',content:prompt}],max_tokens:1024}),signal:AbortSignal.timeout(20000)});if(!r.ok)throw Error('Provider unavailable');return (await r.json()).choices?.[0]?.message?.content});
for(const generate of providers){try{const script=await generate();if(script)return res.status(200).json({script})}catch{}}
return res.status(503).json({error:'No configured provider returned a script'});
}
