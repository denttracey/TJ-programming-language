/* Fixed-work HTTP microserver, NOT a general-purpose HTTP parser or deployment server. */
#include <arpa/inet.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
static int listener, total, requests, timeout_ms;
static _Atomic int next_connection, failures;
static const char expected[]="GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n";
static int sendall(int fd,const char *s) {
    size_t n=strlen(s);
    while(n) {ssize_t k=send(fd,s,n,0);if(k<0&&errno==EINTR)continue;if(k<=0)return 0;s+=k;n-=(size_t)k;}return 1;
}
static int connection(int fd) {
    struct timeval tv={timeout_ms/1000,(timeout_ms%1000)*1000};
    if(setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&tv,sizeof(tv)) || setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&tv,sizeof(tv)))return 0;
    char buf[4096]; size_t used=0, length=sizeof(expected)-1;
    for(int i=0;i<requests;i++) {
        while(used<length){ssize_t n=recv(fd,buf+used,sizeof(buf)-used,0);if(n<0&&errno==EINTR)continue;if(n<=0)return 0;used+=(size_t)n;}
        if(memcmp(buf,expected,length))return 0;
        memmove(buf,buf+length,used-length);used-=length;
        const char *reply=i+1==requests?
          "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 15\r\nConnection: close\r\n\r\n{\"status\":\"ok\"}":
          "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 15\r\nConnection: keep-alive\r\n\r\n{\"status\":\"ok\"}";
        if(!sendall(fd,reply))return 0;
    }return used==0;
}
static void *worker(void *unused) {
    (void)unused;
    while(atomic_fetch_add(&next_connection,1)<total){int fd;do{fd=accept(listener,NULL,NULL);}while(fd<0&&errno==EINTR);if(fd<0){atomic_fetch_add(&failures,1);return NULL;}if(!connection(fd))atomic_fetch_add(&failures,1);close(fd);}return NULL;
}
int main(int argc,char **argv){
    if(argc!=6)return 2;
    int port=atoi(argv[1]),slots=atoi(argv[4]); total=atoi(argv[2]);requests=atoi(argv[3]);timeout_ms=atoi(argv[5]);
    if(port<0||port>65535||total<1||requests<1||requests>100||slots<1||slots>128||timeout_ms<1)return 2;
    signal(SIGPIPE,SIG_IGN); listener=socket(AF_INET,SOCK_STREAM,0);if(listener<0)return 2;
    int one=1;setsockopt(listener,SOL_SOCKET,SO_REUSEADDR,&one,sizeof(one));
    struct sockaddr_in addr={0};addr.sin_family=AF_INET;addr.sin_addr.s_addr=htonl(INADDR_LOOPBACK);addr.sin_port=htons((unsigned short)port);
    socklen_t len=sizeof(addr);if(bind(listener,(struct sockaddr*)&addr,sizeof(addr))||listen(listener,64)||getsockname(listener,(struct sockaddr*)&addr,&len))return 2;
    printf("Listening on 127.0.0.1: %u\n",(unsigned)ntohs(addr.sin_port));fflush(stdout);
    pthread_t threads[128];for(int i=0;i<slots;i++)if(pthread_create(&threads[i],NULL,worker,NULL))return 2;
    for(int i=0;i<slots;i++)pthread_join(threads[i],NULL);close(listener);return atomic_load(&failures)?3:0;
}
