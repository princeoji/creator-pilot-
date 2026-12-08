import {timingSafeEqual} from 'node:crypto';
export default async function handler(req,res){
  res.setHeader('Cache-Control','no-store');
  const expected=Buffer.from('Bearer '+(process.env.APP_ACCESS_TOKEN||''));
  const actual=Buffer.from(req.headers.authorization||'');
  if(!process.env.APP_ACCESS_TOKEN||actual.length!==expected.length||!timingSafeEqual(actual,expected))return res.status(401).json({error:'Unauthorized'});
  if(req.method!=='GET')return res.status(405).json({error:'GET required'});
  const query=req.query?.q;
  if(typeof query!=='string'||!query.trim()||query.length>120)return res.status(400).json({error:'Invalid query'});
  if(!process.env.PEXELS_API_KEY||process.env.ENABLE_ASSETS!=='true')return res.status(503).json({error:'Assets disabled'});
  try{
    const url=new URL('https://api.pexels.com/v1/videos/search');
    url.search=new URLSearchParams({query,orientation:'portrait',per_page:'8'}).toString();
    const r=await fetch(url,{headers:{Authorization:process.env.PEXELS_API_KEY},signal:AbortSignal.timeout(12000)});
    if(!r.ok)return res.status(502).json({error:'Asset provider unavailable'});
    const data=await r.json();
    return res.status(200).json({videos:(data.videos||[]).map(v=>({id:v.id,source:v.url,creator:v.user?.name,preview:v.image,files:(v.video_files||[]).filter(f=>f.file_type==='video/mp4').map(f=>({url:f.link,width:f.width,height:f.height}))}))});
  }catch{return res.status(502).json({error:'Asset provider unavailable'});}
}
