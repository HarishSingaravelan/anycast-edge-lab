FROM quay.io/frrouting/frr:10.7.1
RUN apk add --no-cache curl iproute2-tc iptables iputils mtr tcpdump
COPY daemons vtysh.conf /etc/frr/
COPY service.py /service.py
