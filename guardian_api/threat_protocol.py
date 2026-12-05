"""Subset do contrato público Safe Browsing v5, decodificado pelo Protobuf oficial."""

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory, json_format
from google.protobuf import duration_pb2
from google.protobuf.message import DecodeError


def response_type():
    schema = descriptor_pb2.FileDescriptorProto(
        name='guardian_safebrowsing.proto', package='guardian.safebrowsing', syntax='proto3',
        dependency=['google/protobuf/duration.proto'])
    detail = schema.message_type.add(name='Detail')
    detail.field.add(name='threat_type', number=1, type=5)
    detail.field.add(name='attributes', number=2, type=5, label=3)
    full = schema.message_type.add(name='FullHash')
    full.field.add(name='full_hash', number=1, type=12)
    full.field.add(name='full_hash_details', number=2, type=11, label=3,
                   type_name='.guardian.safebrowsing.Detail')
    response = schema.message_type.add(name='SearchResponse')
    response.field.add(name='full_hashes', number=1, type=11, label=3,
                       type_name='.guardian.safebrowsing.FullHash')
    response.field.add(name='cache_duration', number=2, type=11,
                       type_name='.google.protobuf.Duration')
    pool = descriptor_pool.DescriptorPool()
    pool.AddSerializedFile(duration_pb2.DESCRIPTOR.serialized_pb)
    pool.Add(schema)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName('guardian.safebrowsing.SearchResponse'))


SearchResponse = response_type()


def decode_response(body):
    response = SearchResponse()
    try:
        response.ParseFromString(body)
    except DecodeError as error:
        raise ValueError('Resposta binária inválida') from error
    result = json_format.MessageToDict(response)
    for full in result.get('fullHashes', []):
        for detail in full.get('fullHashDetails', []):
            kind = detail.get('threatType', 0)
            detail['threatType'] = {1: 'MALWARE', 2: 'SOCIAL_ENGINEERING'}.get(kind, str(kind))
            detail['attributes'] = [str(value) for value in detail.get('attributes', [])]
    return result
