import { desk, editable } from './desk.svelte';
import { summary, weight, type Book } from './portfolio';
import { documents } from './evidence';
import { tape } from './tape.svelte';

const concealKey='uxdd:today:concealed';
function initialPrivacy(){
  try{return localStorage.getItem(concealKey)==='yes'}catch{return false}
}
export const share=(amount:number,total:number)=>weight(amount,total).replace('.0%','%');
export const updateFor=(book:Book)=>book.id==='manual'?'update':'edit-'+book.id;

// One document revision, even if several headlines or research questions point to it.
function revision(route:string){
  const doc=documents.find(d=>d.id===(route==='source'?'delivery':route==='doc-memory'?'memory':''));
  return doc && JSON.stringify([doc.id,doc.day,doc.time,doc.evidence]);
}
class Personal {
  hidden=$state(initialPrivacy());
  scope=$state('');
  feed=$state('전체');
  read=$state<string[]>([]);
  history=$state(false);
  variant=$state('기본');
  savedOnly=$state(false);
  own=$derived(this.hidden?[]:desk.ownedBooks);
  chosen=$derived(this.own.find(b=>b.id===this.scope));
  range=$derived(this.chosen?[this.chosen]:this.own);
  writable=$derived(this.range.filter(editable));
  missing=$derived(this.range.find(b=>this.variant==='일부 계좌 미수신'&&b.id==='manual'));
  books=$derived(this.range.filter(b=>b.id!==this.missing?.id));
  valued=$derived(!this.missing && this.variant!=='평가 자료 없음');
  balance=$derived(summary(this.books));
  quiet=$derived(this.variant==='변화 없음');
  delivery=$derived(this.balance.rows.find(r=>r.stock==='한빛전력'));
  chips=$derived(this.balance.allocation.find(a=>a.name==='반도체'));
  latest=$derived(!desk.blank&&!this.quiet?[
    ...(this.delivery?['source']:[]),...(this.chips?['doc-memory']:[])
  ]:[]);
  fresh=$derived(this.latest.filter(route=>!this.seen(route)));
  select(id:string){
    this.scope=id;
    this.history=false;
  }
  toggle(){
    this.hidden=!this.hidden;
    this.feed='전체';
    if(this.hidden&&tape.tab==='관심')tape.tab='종합';
    try{localStorage.setItem(concealKey,this.hidden?'yes':'no')}catch{/* file preview may disable storage */}
  }
  mark(route:string){
    const key=revision(route);
    if(key&&!this.hidden&&!this.read.includes(key))this.read.push(key);
  }
  seen(route:string){return this.read.includes(revision(route)??'')}
}
export const personal=new Personal();
