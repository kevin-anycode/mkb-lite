/**
 * 网页一键收藏 bookmarklet：拖到浏览器书签栏后，在任意网页点一下即可把
 * 当前页面正文收藏进 MKB。
 *
 * - token 内嵌脚本（决策点 ⑲）：install-token 持久化于本机，跨重启有效；
 * - 从浏览器已渲染 DOM 取正文（SPA/登录页覆盖率高于服务端抓静态源），
 *   发送前剪裁 script/style/nav 等噪音节点并截断到 1.5MB（服务端请求体
 *   上限 2MB，留出 JSON 包裹余量）；
 * - 带文字选区时只收藏选中文本；
 * - 反馈用 alert：服务未启动 / 401 / 重复收藏都有明确文案。
 */

const MAX_HTML_CHARS = 1_500_000;

export function buildBookmarklet(origin: string, token: string): string {
  const safeOrigin = JSON.stringify(origin.replace(/\/+$/, ""));
  const safeToken = JSON.stringify(token);
  const script = `(function(){
var ORIGIN=${safeOrigin},TOKEN=${safeToken};
var sel="";
try{var w=window.getSelection();if(w){sel=String(w);}}catch(e){}
var clean=document.createElement("div");
var clone=document.body?document.body.cloneNode(true):document.createElement("div");
clean.appendChild(clone);
var kill=clean.querySelectorAll("script,style,noscript,svg,iframe,canvas,nav,header,footer,aside,form,button,select,textarea,video,audio,object,embed,template,link,meta");
for(var i=0;i<kill.length;i++){if(kill[i].parentNode){kill[i].parentNode.removeChild(kill[i]);}}
var html=clean.innerHTML||"";
if(html.length>${MAX_HTML_CHARS}){html=html.slice(0,${MAX_HTML_CHARS});}
fetch(ORIGIN+"/v1/web-clips",{method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+TOKEN},body:JSON.stringify({url:location.href.split("#")[0],title:document.title,html:html,selected_text:sel||null})})
.then(function(r){return r.json().catch(function(){return null;}).then(function(j){
if(j&&j.data){alert(j.data.duplicate?"MKB：这个网页已经收藏过了":"MKB：收藏成功，正文正在导入文件库");}
else{alert("MKB 收藏失败："+((j&&j.error&&j.error.message)||("HTTP "+r.status)));}
});})
.catch(function(){alert("MKB 收藏失败：无法连接本机服务，请确认 MKB 正在运行。");});
})();`;
  return `javascript:${encodeURIComponent(script)}`;
}
