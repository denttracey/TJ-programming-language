/* Kernel event backend unit: wake pipe, actual data, EOF, ignored fds and
 * fallback on invalid descriptors. This is independent of compiler code. */
#include "../runtime/tj_runtime.c"
#if TJ_FIBER_SUPPORTED && TJ_HAVE_REACTOR
static void check(int ok,const char *msg){if(!ok){fprintf(stderr,"reactor unit: %s\n",msg);exit(1);}}
static void *delayed_write(void *ptr){int fd=*(int*)ptr;struct timespec ts={0,3000000};nanosleep(&ts,NULL);char byte='Z';check(write(fd,&byte,1)==1,"delayed write");return NULL;}
int main(void){
 TJReactor r;check(tj_reactor_init(&r),"native event queue initialization");tj_io_trace=1;
 int pair[2];check(socketpair(AF_UNIX,SOCK_STREAM,0,pair)==0,"socketpair");
 struct pollfd fds[3]={{pair[0],POLLIN,0},{pair[0],POLLIN,0},{-1,POLLIN,0}};
 TJFiber f={0};f.state=TJ_FIBER_IO;f.pollfds=fds;f.poll_count=3;
 pthread_t writer;check(pthread_create(&writer,NULL,delayed_write,&pair[1])==0,"data thread");
 f.state=TJ_FIBER_IO;f.deadline=tj_slice_clock()+1000000000ULL;tj_reactor_wait(&r,&f);pthread_join(writer,NULL);
 check(f.state==TJ_FIBER_READY&&f.io_result==2&&fds[0].revents==POLLIN&&fds[1].revents==POLLIN,"direct duplicate dispatch");
 int raw=poll(fds,3,0);fprintf(stderr,"reactor raw poll: count=%d flags=%x,%x,%x\n",raw,(unsigned short)fds[0].revents,(unsigned short)fds[1].revents,(unsigned short)fds[2].revents);
 check(tj_poll_many_entries(fds,3,0)==2&&(fds[0].revents&POLLIN)&&(fds[1].revents&POLLIN)&&!fds[2].revents,"duplicate socket readiness");
 struct pollfd mixed[4]={{pair[0],POLLIN,0},{pair[0],POLLOUT,0},{pair[0],0,0},{-1,POLLIN,0}};
 check(tj_poll_many_entries(mixed,4,0)==2&&(mixed[0].revents&POLLIN)&&!(mixed[0].revents&POLLOUT)&&(mixed[1].revents&POLLOUT)&&!(mixed[1].revents&POLLIN)&&!mixed[2].revents&&!mixed[3].revents,"mixed duplicate interests");
 char byte;check(read(pair[0],&byte,1)==1&&byte=='Z',"payload mismatch");
 check(atomic_load(&tj_io_native_reported),"native wait did not execute");
 /* Wake-only wait from a separate thread; no user fd becomes ready. */
 check(pthread_create(&writer,NULL,delayed_write,&r.wake_write)==0,"wake thread");
 f.state=TJ_FIBER_IO;f.deadline=tj_slice_clock()+1000000000ULL;tj_reactor_wait(&r,&f);pthread_join(writer,NULL);
 check(f.state==TJ_FIBER_IO&&tj_poll_many_entries(fds,3,0)==0,"wake invented socket event");
 check(r.reuses>0,"idle registration not reused");
 /* Independent waiters share the same descriptor in the native snapshot. */
 struct pollfd otherfd={pair[0],POLLIN,0};TJFiber other={0};other.state=TJ_FIBER_IO;other.pollfds=&otherfd;other.poll_count=1;
 f.state=TJ_FIBER_IO;f.next=&other;f.deadline=other.deadline=tj_slice_clock()+1000000000ULL;
 check(pthread_create(&writer,NULL,delayed_write,&pair[1])==0,"shared data thread");
 tj_reactor_wait(&r,&f);pthread_join(writer,NULL);
 check(f.state==TJ_FIBER_READY&&f.io_result==2&&other.state==TJ_FIBER_READY&&other.io_result==1,"shared socket direct dispatch");
 check(tj_poll_many_entries(fds,3,0)==2&&tj_poll_many_entries(&otherfd,1,0)==1,"shared socket waiters");
 check(read(pair[0],&byte,1)==1&&byte=='Z',"shared waiter payload mismatch");f.next=NULL;
 close(pair[1]);f.state=TJ_FIBER_IO;f.deadline=tj_slice_clock()+1000000000ULL;tj_reactor_wait(&r,&f);
 check(tj_poll_many_entries(fds,3,0)==2&&(fds[0].revents&(POLLIN|POLLHUP)),"EOF not delivered");
 /* Invalid descriptor registration must not wedge the reactor. */
 int bad=dup(pair[0]);check(bad>=0,"duplicate fd");close(bad);fds[0].fd=bad;fds[1].fd=-1;
 f.state=TJ_FIBER_IO;f.deadline=tj_slice_clock()+1000000000ULL;tj_reactor_wait(&r,&f);
 check(f.state==TJ_FIBER_READY&&f.io_result==1&&(fds[0].revents&POLLNVAL),"invalid descriptor dispatch");
 check(atomic_load(&tj_io_fallback_reported),"invalid descriptor did not exercise fallback");
 check(tj_poll_many_entries(fds,3,0)==1&&(fds[0].revents&POLLNVAL),"fallback changed invalid fd semantics");
 fds[1]=(struct pollfd){bad,0,0};
 check(tj_poll_many_entries(fds,3,0)==2&&(fds[0].revents&POLLNVAL)&&(fds[1].revents&POLLNVAL),"duplicate invalid descriptor semantics");fds[1].fd=-1;
 /* Restore a valid descriptor and prove the queue recovers. */
 atomic_store(&tj_io_native_reported,0);fds[0].fd=pair[0];f.state=TJ_FIBER_IO;f.deadline=tj_slice_clock()+1000000000ULL;tj_reactor_wait(&r,&f);
 check(tj_poll_many_entries(fds,3,0)==1&&atomic_load(&tj_io_native_reported),"native event queue failed to recover");
 check(r.dispatches>=5&&r.confirmations>0&&r.direct_events>0,"missing native dispatch statistics");
 tj_reactor_clear(&r);close(pair[0]);close(r.queue);close(r.wake_read);close(r.wake_write);tj_libc_free(r.fds);tj_libc_free(r.registered);tj_libc_free(r.events);
 puts("Native reactor kernel readiness, wake, EOF and fallback: PASS");return 0;
}
#else
int main(void){fputs("native reactor unsupported\n",stderr);return 2;}
#endif
