const kind=document.querySelector('#kind');
if(kind){
  const examples={
    wellfound:'https://wellfound.com/role/l/react-developer/india',
    lever:'https://jobs.lever.co/company',
    greenhouse:'https://job-boards.greenhouse.io/razorpaysoftwareprivatelimited',
    ashby:'https://jobs.ashbyhq.com/posthog',
    linkedin:'https://www.linkedin.com/jobs/',indeed:'https://in.indeed.com',
    jobgether:'https://jobgether.com',glassdoor:'https://www.glassdoor.com',cutshort:'https://cutshort.io'};
  const update=()=>{
    const k=kind.value, box=document.querySelector('#wellfound');
    box.hidden=k!=='wellfound';
    box.querySelectorAll('input').forEach(el=>el.disabled=box.hidden);
    document.querySelector('#address').placeholder=examples[k]||'https://…';
    document.querySelector('#hint').textContent=k==='wellfound'?'Paste a public role or location page. Login is needed only for live applications.':(['lever','greenhouse','ashby'].includes(k)?'Paste a company job board URL. Matching jobs go to review.':k==='other'?'Track this source and enter jobs in Reports.':'Use Gmail alerts or add jobs manually. No portal password needed.');
  };
  kind.addEventListener('change',update);update();
}
document.addEventListener('submit',event=>{
  const f=event.target;
  if(f.dataset.confirm && !confirm(f.dataset.confirm)){event.preventDefault();return}
  if(f.dataset.wait){const b=event.submitter;if(b){b.textContent=f.dataset.wait;b.setAttribute('aria-busy','true')}}
});
