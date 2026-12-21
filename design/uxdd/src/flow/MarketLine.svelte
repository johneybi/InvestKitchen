<script lang="ts">
  let {path,large=false,color}:{path:number[];large?:boolean;color?:string}=$props();
  const key=$props.id();
  const min=$derived(Math.min(...path)), range=$derived(Math.max(...path)-min||1);
  const y=(v:number)=>50-46*(v-min)/range;
  const points=$derived(path.map((p,i)=>[i*240/(path.length-1),y(p)].join(',')).join(' '));
  const ink=$derived(color??(path.at(-1)!>=path[0]?'#d6413b':'#2967c7'));
</script>
<svg class:large viewBox="0 0 240 54" preserveAspectRatio="none" aria-hidden="true">
  <defs><linearGradient id={key} x1="0" y1="0" x2="0" y2="1"><stop stop-color={ink} stop-opacity=".19"/><stop offset="100%" stop-color={ink} stop-opacity=".01"/></linearGradient></defs>
  <polygon points={'0,54 '+points+' 240,54'} fill={'url(#'+key+')'}/>
  <line x1="0" x2="240" y1={y(path[0])} y2={y(path[0])} stroke="#a9b4c2" stroke-dasharray="3,3" vector-effect="non-scaling-stroke"/>
  <polyline {points} fill="none" stroke={ink} stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
</svg>
<style>
  svg{display:block;width:100%;height:54px;min-width:0}
  .large{height:144px}
</style>
