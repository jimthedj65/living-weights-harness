import sys,struct,hashlib,os
d=open(sys.argv[1],'rb').read(); out=sys.argv[2] if len(sys.argv)>2 else None
i=0; n=0
while True:
    i=d.find(b'\x03\x02\x23\x07',i)
    if i<0: break
    magic,ver,gen,bound,schema=struct.unpack_from('<5I',d,i)
    if schema!=0 or ver>>16!=1 or bound>1<<20: i+=4; continue
    o=i+20; ok=True; entry=''
    while o+4<=len(d):
        w=struct.unpack_from('<I',d,o)[0]; wc=w>>16; op=w&0xffff
        if wc==0 or op>6000: break
        if op==15: entry=d[o+12:o+wc*4].split(b'\0')[0].decode('latin1')
        o+=wc*4
        if op==56 and struct.unpack_from('<I',d,o)[0]>>16==0: break
    # trim: stop at last OpFunctionEnd(56)
    blob=d[i:o]
    print(n, hex(i), len(blob), 'ver=%d.%d'%((ver>>16)&255,(ver>>8)&255), 'gen=0x%08x'%gen, 'entry='+entry, hashlib.sha256(blob).hexdigest()[:16])
    if out: open(os.path.join(out,'%02d.spv'%n),'wb').write(blob)
    n+=1; i=o
