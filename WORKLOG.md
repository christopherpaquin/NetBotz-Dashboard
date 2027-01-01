# Worklog

## 2027-01-01 12:11
**Task:** First version of the NetBotz dashboard.
**Decision:** Standard-library Python as a systemd user service, no container. Display settings live in a hand-editable dashboard.conf that the web page rewrites line by line; secrets stay in .env. Samples are stored at real time (device time minus measured clock offset).
**Why:** Others with old hardware should be able to install it with no dependencies or root. The appliance shifts its stored history when its clock is corrected, so device timestamps cannot be used as keys. Advanced View's licence forbids decompiling it, so everything comes from the appliance's own web page.
**Progress:** Running against a Rack Monitor 450. Only that model is tested.
