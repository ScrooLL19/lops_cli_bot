#!/bin/sh
# LOPS: задать публичные DNS на интерфейсе с маршрутом по умолчанию.
#
# Зачем: DHCP часто отдаёт DNS роутера, который ненадёжно резолвит внешние
# домены (в т.ч. домен Mini App), а per-link DNS перекрывает глобальный DNS
# из /etc/systemd/resolved.conf.d.
# Скрипт принудительно ставит 1.1.1.1/8.8.8.8 на интерфейс(ы) с default-route.
for dev in $(ip -o -4 route show to default 2>/dev/null | awk '{print $5}' | sort -u); do
  resolvectl dns "$dev" 1.1.1.1 8.8.8.8 || true
  resolvectl domain "$dev" '~.' || true
done
resolvectl flush-caches || true
