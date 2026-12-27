from pathlib import Path

from starter.tools import ATTACH, read_attachment

directory = Path(ATTACH)

for file in directory.glob("*.txt"):

    result = read_attachment.invoke({
        "file_name": file.name
    })

    print(read_attachment.name)
    print(read_attachment.description)
    print(read_attachment.args)

    print(result)

    break