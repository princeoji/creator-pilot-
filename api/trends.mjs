import {timingSafeEqual} from 'node:crypto';
export default async function handler(req,res){
res.setHeader('Cache-Control','no-store');
const a=Buffer.from(req.headers.authorization||''), b=Buffer.from('Bearer '+(process.env.APP_ACCESS_TOKEN||''));
if(!process.env.APP_ACCESS_TOKEN||a.length!==b.length||!timingSafeEqual(a,b))return res.status(401).json({error:'Unauthorized'});
if(req.method!=='GET')return res.status(405).json({error:'GET required'});
if(!process.env.YOUTUBE_API_KEY||process.env.ENABLE_TRENDS!=='true')return res.status(503).json({error:'Trend discovery not configured'});
const region=req.query?.region||'IN';
if(typeof region!=='string'||!/^[A-Z]{2}$/.test(region))return res.status(400).json({error:'Invalid region'});
try{
const url=new URL('https://www.googleapis.com/youtube/v3/videos');
url.search=new URLSearchParams({part:'snippet,statistics',chart:'mostPopular',regionCode:region,maxResults:'20',key:process.env.YOUTUBE_API_KEY});
const r=await fetch(url,{signal:AbortSignal.timeout(12000)});
if(!r.ok)return res.status(502).json({error:'YouTube unavailable'});
const data=await r.json();
return res.status(200).json({items:(data.items||[]).map(v=>({id:v.id,title:v.snippet?.title,channel:v.snippet?.channelTitle,views:v.statistics?.viewCount}))});
}catch{return res.status(502).json({error:'YouTube unavailable'});}
}
