"""Build ordinary PE/COFF objects with the existing GNU compiler and PE linker."""
from pathlib import Path
import re
import struct
import subprocess as sp

root = Path(__file__).resolve().parent
build = root / "build"
build.mkdir(exist_ok=True)

def run(*args):
    sp.run(args, check=True)

def relocations(elf):
    current = None
    for line in sp.check_output(["readelf","-rW",elf],text=True).splitlines():
        header = re.match(r"Relocation section '\.rela(.*?)'",line)
        if header:
            current = header.group(1)
            continue
        item = re.match(r"([0-9a-f]+)\s+[0-9a-f]+\s+R_X86_64_(\w+)\s+[0-9a-f]+\s+(\S+)\s+([+-])\s+([0-9a-f]+)$",line.strip())
        if item:
            addr, kind, sym, sign, addend = item.groups()
            yield current,int(addr,16),kind,sym,int(addend,16)*(-1 if sign=="-" else 1)
        elif re.search("R_X86_64_",line):
            raise ValueError(line)

def convert(elf, coff):
    run("objcopy","-O","pe-x86-64",elf,coff)
    data=bytearray(Path(coff).read_bytes())
    _,count,_,table,nsym,opts,_=struct.unpack_from("<HHIIIHH",data)
    strings=table+18*nsym
    names={}
    def str_at(offset):
        start=strings+offset
        return data[start:data.index(0,start)].decode()
    i=0
    while i<nsym:
        start=table+18*i
        name=data[start:start+8]
        if name[:4]==b"\0"*4:
            name=str_at(struct.unpack_from("<I",name,4)[0])
        else:
            name=name.split(b'\0')[0].decode()
        names[name]=i
        i+=1+data[start+17]
    sections={}
    missing={}
    for i in range(count):
        header=20+opts+i*40
        name=data[header:header+8].split(b'\0')[0]
        if name.startswith(b'/'):
            offset=strings+int(name[1:])
            name=data[offset:data.index(0,offset)]
        _,_,_,raw,rel,_,nrel,_,_=struct.unpack_from("<IIIIIIHHI",data,header+8)
        sections[name.decode()]=(i+1,raw,{struct.unpack_from("<I",data,rel+10*j)[0]:rel+10*j for j in range(nrel)})
    for sect,offset,kind,sym,addend in relocations(elf):
        _,raw,entries=sections[sect]
        rel=entries[offset]
        if sym in names:
            sym_index=names[sym]
        elif sym in sections:
            sym_index=missing.setdefault(sym,nsym+len(missing))
        else:
            raise ValueError((sect,offset,kind,sym))
        struct.pack_into("<I",data,rel+4,sym_index)
        if kind in ("PLT32","PC32"):
            out,val=4,addend+4
        elif kind=="64":
            out,val=1,addend
        elif kind in ("32","32S") and sect.startswith(".idata"):
            out,val=3,addend
        else:
            raise ValueError((sect,offset,kind,addend))
        struct.pack_into("<H",data,rel+8,out)
        struct.pack_into("<Q" if out==1 else "<I",data,raw+offset,val % (2**(64 if out==1 else 32)))
    new_symbols=bytearray()
    for name in missing:
        index=sections[name][0]
        encoded=name.encode()
        if len(encoded)>8:
            offset=len(data)-strings
            data.extend(encoded+b"\0")
            encoded=struct.pack("<II",0,offset)
        new_symbols.extend(struct.pack("<8sIhHBB",encoded,0,index,0,3,0))
    struct.pack_into("<I",data,strings,len(data)-strings)
    data[strings:strings]=new_symbols
    struct.pack_into("<I",data,12,nsym+len(missing))
    Path(coff).write_bytes(data)

def make_imports(groups):
    lines=[]
    def section(n): lines.append('.section .idata$'+str(n)+',"aw"')
    section(2)
    for i,dll in enumerate(groups):
        lines += [f".long lookup{i}",".long 0",".long 0",f".long dll{i}",f".long iat{i}"]
    section(3)
    lines += [".zero 20"]
    for i,(dll,names) in enumerate(groups.items()):
        section(4)
        lines += [".balign 8",f"lookup{i}:"]
        for name in names: lines += [f".long hint_{name}",".long 0"]
        lines += [".quad 0"]
        section(5)
        lines += [".balign 8",f"iat{i}:"]
        for name in names: lines += [f"__imp_{name}:",f".long hint_{name}",".long 0"]
        lines += [".quad 0"]
        section(6)
        for name in names: lines += [".balign 2",f"hint_{name}:",".short 0",f'.asciz "{name}"']
        lines += [f"dll{i}:",f'.asciz "{dll}"']
        lines += [".text"]
        for name in names: lines += [f".globl {name}",f"{name}:",f"jmp *__imp_{name}(%rip)"]
    assembly=build/"imports.s"
    assembly.write_text("\n".join(lines)+"\n")
    run("as","--64","-o",build/"imports.elf",assembly)
    convert(build/"imports.elf",build/"imports.o")
    return build/"imports.o"

def binary(sources, groups, dest):
    objects=[]
    for source in sources:
        source=Path(source)
        elf=build/(source.stem+".elf")
        coff=build/(source.stem+".o")
        run("gcc","-std=c11","-Wall","-Wextra","-Werror","-Os","-ffreestanding","-fpie",
            "-fno-stack-protector","-fno-unwind-tables","-fno-asynchronous-unwind-tables",
            "-fno-jump-tables","-mno-stack-arg-probe","-fshort-wchar","-mabi=ms","-mno-red-zone",
            "-fno-ident","-c",source,"-o",elf)
        convert(elf,coff)
        objects.append(coff)
    dep=make_imports(groups)
    run("ld","-mi386pep","--no-insert-timestamp","--subsystem","windows:6.2",
        "--entry","entry","--dynamicbase","--nxcompat","--enable-reloc-section",
        "--stack","0x400000,0x20000","--strip-all","-o",dest,*objects,dep)
