/* The compact representation never hides a reference to another allocation. */
#include "../runtime/tj_runtime.c"
static void require(int ok,const char *why){if(!ok){fprintf(stderr,"compact values: %s\n",why);exit(1);}}
static TJHeap *hdr(void *p){return (TJHeap*)p-1;}
static void collect(void){tj_heap_publish();tj_collect_heap();tj_stats_snapshot();}
static void full(void){tj_gc_minor_streak=tj_gc_major_interval;collect();}
int main(int argc,char **argv){
 if(argc>1&&!strcmp(argv[1],"parallel"))tj_parallel_enable();
 TJGCFrame frame;void *roots[8]={0};tj_gc_enter(&frame,roots,8);
 const char *long_text="abcdefghijklmnopqrstuvwxyz ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789";
 V *s=tj_string((char*)long_text);roots[0]=s;
 require(s->text_len==strlen(long_text)&&!strcmp(s->x.s,long_text),"long string");
 require(hdr(s)->h.atomic==tj_compact_values,"string descriptor/atomic mode");
 if(tj_compact_values)require((uintptr_t)s->x.s>(uintptr_t)s&&(uintptr_t)s->x.s+strlen(long_text)<(uintptr_t)s+hdr(s)->h.size,"inline extent");
 V *empty=tj_array_fixed(0,NULL);roots[1]=empty;
 require((empty->x.a.a==NULL)==tj_compact_values,"empty array backing");
 V *parts=tj_array(3,tj_string(""),tj_string("abc"),tj_string(""));roots[2]=parts;
 V *joined=tj_join_strings(parts,tj_string("::"));roots[3]=joined;require(!strcmp(joined->x.s,"::abc::"),"join");
 V *split=tj_split(joined,tj_string("::"));roots[4]=split;require(split->x.a.n==3&&!strcmp(split->x.a.a[1]->x.s,"abc"),"split");
 char type[24]="TransientType", field[24]="transientField";V *args[2]={(V*)field,s};
 V *obj=tj_struct_fixed(type,1,args);roots[5]=obj;
 memset(type,'X',strlen(type));memset(field,'Y',strlen(field));
 require(!strcmp(obj->x.o.type,"TransientType")&&!strcmp(obj->x.o.names[0],"transientField"),"stack name lifetime");
 if(tj_compact_values)require(hdr(obj->x.o.names)->h.atomic,"packed names not atomic");
 for(unsigned i=0;i<4;i++)collect();
 V *child=tj_string("young child");tj_setfield(obj,"transientField",child);tj_push(empty,child);collect();
 require(tj_field(obj,"transientField")==child&&empty->x.a.a[0]==child&&!strcmp(child->x.s,"young child"),"managed field or grown array");
 /* Root only the interior text pointer (not its wrapper). The managed address
  * index must keep the storage live, including an inline long-string tail. */
 roots[0]=s->x.s+3;roots[1]=roots[2]=roots[3]=roots[4]=roots[5]=NULL;full();
 require(!strcmp((char*)roots[0],long_text+3),"interior text root reclaimed");
 if(tj_compact_values)require(tj_heap_count==1,"unexpected retained text blocks");
 roots[0]=NULL;full();require(!tj_heap_count&&!tj_heap_bytes,"dead compact values leaked");
 tj_gc_leave(&frame);puts("Compact values and interior roots: PASS");return 0;
}
