import sys
from run import *
kw = eval('dict(%s)' % (sys.argv[1] if len(sys.argv) > 1 else ''))
nw, m, c = start(**kw)
end(nw, 120)
for l in m.log[:int(sys.argv[2]) if len(sys.argv) > 2 else 60]:
    print(*l)
print(nw.log, c and (c.done, c.state, c.events), nw.uncaught)
