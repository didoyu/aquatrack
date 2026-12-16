#include "sketch_nov23a/NetworkPolicy.h"
#include <cassert>
#include <initializer_list>
using namespace aqua;

struct Flash {
  Profile data{};
  size_t size = 0;
  int writes = 0;
  bool broken = false;
  size_t getBytesLength(const char*) { return size; }
  size_t getBytes(const char*, void* out, size_t n) { memcpy(out, &data, n); return n; }
  size_t putBytes(const char*, const void* src, size_t n) {
    if (broken) return 0;
    ++writes;
    memcpy(&data, src, n);
    return size = n;
  }
};

int main() {
  for (auto ip : {"10.0.0.2", "172.16.2.3", "172.31.255.1", "192.168.0.2"}) assert(privateIP(ip));
  for (auto ip : {"", "127.0.0.1", "172.32.0.1", "192.168.0.300", "010.2.2.2",
                  "1.2.3.4", "10.1.1", "10.0.0.1:80", "10.0.0.1/evil"}) assert(!privateIP(ip));
  Profile a{}, p{1,"test","12345678","10.0.0.2"};
  Flash flash;
  assert(!load(flash, a));
  assert(save(flash, p, a) && save(flash, p, a) && flash.writes == 1);
  Profile reboot{};
  assert(load(flash, reboot) && !strcmp(reboot.ssid, "test"));
  p.password[7] = 0;
  assert(!save(flash, p, a));
  p = a; p.ssid[0] = 0;
  assert(!valid(p));
  p = a; p.ssid[0] = 'X'; flash.broken = true;
  assert(!save(flash, p, a) && !strcmp(a.ssid, "test"));
  flash.size--;
  assert(!load(flash, a));
  flash.size++; memset(flash.data.ssid, 'x', sizeof flash.data.ssid);
  assert(!load(flash, a));
  flash.data = p; flash.data.version++;
  assert(!load(flash, a));
  int calls = 0;
  auto probe = [&](const char* host) { ++calls; return !strcmp(host, "10.0.0.2"); };
  assert(discover("10.0.0.1", a.fallback, probe) && calls == 2);
  assert(discover("10.0.0.2", a.fallback, probe) && calls == 3);
  assert(discover("8.8.8.8", a.fallback, probe) && calls == 4);
  assert(!discover("10.0.0.1", "10.0.0.1", probe) && calls == 5);
  Backoff b; uint32_t now = 0xffffff00;
  for (uint32_t ms : {5000, 10000, 20000, 40000, 60000, 60000}) {
    b.fail(now); assert(!due(now+ms-1, b.deadline)); now += ms; assert(due(now,b.deadline));
  }
  b.reset(now); assert(due(now, b.deadline) && b.wait == 5000);
  Snapshot inflight;
  unsigned long lastSuccess = 0;
  float litres = 5;
  uint32_t pulses = 20;
  inflight.start(4, 16, 5000);
  inflight.finish(false, litres, pulses, lastSuccess);
  assert(!inflight.pending && litres == 5 && pulses == 20 && lastSuccess == 0);
  inflight.start(litres, pulses, 10000);
  litres += 1;
  pulses += 4;
  inflight.finish(true, litres, pulses, lastSuccess);
  inflight.finish(true, litres, pulses, lastSuccess);
  assert(litres == 1 && pulses == 4 && lastSuccess == 10000);
  puts("Network policy checks passed.");
}
