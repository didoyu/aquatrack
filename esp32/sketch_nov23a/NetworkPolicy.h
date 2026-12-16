#pragma once
#include <stdint.h>
#include <string.h>
#include <stdio.h>

namespace aqua {
struct Profile {
  uint32_t version;
  char ssid[33];
  char password[64];
  char fallback[16];
};

inline bool privateIP(const char* text) {
  unsigned parts[4] = {};
  const char* cursor = text;
  for (unsigned i = 0; i < 4; ++i) {
    const char* start = cursor;
    while (*cursor >= '0' && *cursor <= '9') {
      if (cursor - start >= 3) return false;
      parts[i] = 10 * parts[i] + (*cursor++ - '0');
    }
    if (cursor == start || (cursor - start > 1 && *start == '0') || parts[i] > 255) return false;
    if (i < 3 && *cursor++ != '.') return false;
  }
  return !*cursor && (parts[0] == 10 || (parts[0] == 172 && parts[1] >= 16 && parts[1] <= 31)
                     || (parts[0] == 192 && parts[1] == 168));
}

inline bool field(const char* s, size_t limit, size_t minimum) {
  for (size_t i = 0; i < limit; i++) {
    if (!s[i]) return i >= minimum;
    if ((unsigned char)s[i] < 32 || s[i] == 127) return false;
  }
  return false;
}

inline bool valid(const Profile& p) {
  return p.version == 1 && field(p.ssid, sizeof p.ssid, 1)
         && field(p.password, sizeof p.password, 8)
         && field(p.fallback, sizeof p.fallback, 0)
         && (!p.fallback[0] || privateIP(p.fallback));
}

inline bool due(uint32_t now, uint32_t deadline) {
  return int32_t(now - deadline) >= 0;
}

// One in-flight snapshot. ACK only what actually left the device.
struct Snapshot {
  bool pending = false;
  float litres = 0;
  uint32_t pulses = 0;
  uint32_t time = 0;
  void start(float volume, uint32_t count, uint32_t sampledAt) {
    pending = true;
    litres = volume;
    pulses = count;
    time = sampledAt;
  }
  void finish(bool accepted, float& volume, uint32_t& count, unsigned long& lastSuccess) {
    if (pending && accepted) {
      volume = volume > litres ? volume - litres : 0.0f;
      count -= pulses;
      lastSuccess = time;
    }
    pending = false;
  }
};

struct Backoff {
  uint32_t deadline = 0, wait = 5000;
  void reset(uint32_t now) { deadline = now; wait = 5000; }
  void fail(uint32_t now) {
    deadline = now + wait;
    wait = wait >= 30000 ? 60000 : wait * 2;
  }
};

template<class Probe>
bool discover(const char* mdns, const char* fallback, Probe probe) {
  if (privateIP(mdns) && probe(mdns)) return true;
  return strcmp(mdns, fallback) && privateIP(fallback) && probe(fallback);
}

template<class Storage>
bool load(Storage& storage, Profile& out) {
  Profile p{};
  if (storage.getBytesLength("profile") != sizeof p ||
      storage.getBytes("profile", &p, sizeof p) != sizeof p || !valid(p)) return false;
  out = p;
  return true;
}

template<class Storage>
bool save(Storage& storage, const Profile& candidate, Profile& active) {
  if (!valid(candidate)) return false;
  if (memcmp(&active, &candidate, sizeof active) == 0) return true;
  if (storage.putBytes("profile", &candidate, sizeof candidate) != sizeof candidate) return false;
  Profile check{};
  if (!load(storage, check) || memcmp(&candidate, &check, sizeof check)) return false;
  active = candidate;
  return true;
}
}  // namespace aqua
