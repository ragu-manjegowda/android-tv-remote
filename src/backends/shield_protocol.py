# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import asyncio

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory


def _messages():
    schema = descriptor_pb2.FileDescriptorProto(
        name="desktop_trackpad.proto", syntax="proto3"
    )
    field = descriptor_pb2.FieldDescriptorProto
    unsigned, binary, string = (
        field.TYPE_UINT32,
        field.TYPE_BYTES,
        field.TYPE_STRING,
    )
    definitions = {
        "Envelope": [("service", 1, unsigned), ("body", 2, binary)],
        "Hello": [
            ("command", 1, unsigned),
            ("name", 2, string),
            ("os", 3, unsigned),
            ("capabilities", 5, unsigned),
        ],
        "Auth": [("command", 1, unsigned), ("detail", 2, binary)],
        "Access": [("level", 1, unsigned)],
        "Pin": [("code", 1, string), ("device", 2, string)],
        "PairResult": [
            ("result", 1, unsigned),
            ("key", 3, binary),
            ("cert", 4, binary),
        ],
        "Mouse": [
            ("request", 1, unsigned),
            ("accessory", 2, unsigned),
            ("input", 4, unsigned),
            ("state", 5, unsigned),
            ("values", 6, field.TYPE_SINT32),
        ],
    }
    for name, entries in definitions.items():
        message = schema.message_type.add(name=name)
        for attr, number, kind in entries:
            message.field.add(
                name=attr,
                number=number,
                type=kind,
                label=(
                    field.LABEL_REPEATED if attr == "values" else field.LABEL_OPTIONAL
                ),
            )
    file_descriptor = descriptor_pool.DescriptorPool().Add(schema)
    return [
        message_factory.GetMessageClass(file_descriptor.message_types_by_name[name])
        for name in definitions
    ]


Envelope, Hello, Auth, Access, Pin, PairResult, Mouse = _messages()
HANDSHAKE, AUTH, VIRTUAL_INPUT = 1, 10, 1001
ACCESS, REQUEST_PIN, PIN_CHALLENGE, SUBMIT_PIN, PAIR_RESULT = (
    1000,
    1101,
    1103,
    1105,
    2101,
)
MOUSE, SET_RANGE, COMMAND = 2, 12, 20
BUTTON, RELATIVE, WHEEL = 10, 20, 22


def packet(service, message):
    return Envelope(
        service=service, body=message.SerializeToString()
    ).SerializeToString()


def mouse_packet(input_type, *values, state=0, request=COMMAND):
    return packet(
        VIRTUAL_INPUT,
        Mouse(
            request=request,
            accessory=MOUSE,
            input=input_type,
            state=state,
            values=values,
        ),
    )


async def _varint(reader):
    value = 0
    for shift in range(0, 64, 7):
        byte = (await reader.readexactly(1))[0]
        value |= (byte & 127) << shift
        if byte < 128:
            return value
    raise ValueError("Invalid Shield message header.")


async def read_packet(reader):
    service = None
    while True:
        tag = await _varint(reader)
        if tag == 8:
            service = await _varint(reader)
        elif tag in (24, 40):
            await _varint(reader)
        elif tag == 18 and service is not None:
            size = await _varint(reader)
            if size > 256 * 1024:
                raise ValueError("Shield message is too large.")
            return service, await reader.readexactly(size)
        else:
            raise ValueError("Unrecognized Shield message framing.")


async def wait_auth(reader, command):
    async def receive():
        while True:
            service, body = await read_packet(reader)
            if service == AUTH:
                auth = Auth.FromString(body)
                if auth.command == command:
                    return auth.detail

    return await asyncio.wait_for(receive(), 15)
