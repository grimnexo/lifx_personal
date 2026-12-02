"""Machine-readable contract for the optional REST integration."""
from copy import deepcopy

RESOURCES = ('lights', 'groups', 'scenes', 'patterns', 'global-presets', 'schedules')
CONTROL = {
    'power': {'type': 'boolean'},
    'h': {'type': 'number', 'minimum': 0, 'maximum': 360},
    's': {'type': 'number', 'minimum': 0, 'maximum': 100},
    'b': {'type': 'number', 'minimum': 0, 'maximum': 100},
    'k': {'type': 'number', 'minimum': 1500, 'maximum': 9000},
    'transition': {'type': 'number', 'minimum': 0, 'maximum': 7200},
}
COMMAND = {'type': 'object', 'properties': CONTROL, 'additionalProperties': False,
           'anyOf': [{'required': [k]} for k in CONTROL if k != 'transition']}
TARGETS = {'type': 'object', 'required': ['lights'], 'properties': {
    'lights': {'type': 'array', 'minItems': 1, 'items': {'type': 'string'}}}}
OPERATIONS = [
    ('POST', '/light/{id}', 'set_light', 'lights:control', COMMAND),
    ('POST', '/group/{id}', 'set_group', 'groups:control', COMMAND),
    ('POST', '/all', 'set_all', 'all:control', COMMAND),
    ('POST', '/scene/{id}/apply', 'apply_scene', 'scenes:control', None),
    ('POST', '/pattern/{id}/apply', 'apply_pattern', 'patterns:control', TARGETS),
    ('POST', '/stop-lights', 'stop_lights', 'patterns:control', TARGETS),
    ('POST', '/light/{id}/global-preset/{preset_id}', 'apply_global_preset', 'presets:apply', None),
]


def specification():
    paths = {}
    def add(method, path, name, scope, body=None, filters=False):
        params = [{'name': key, 'in': 'path', 'required': True, 'schema': {'type': 'string'}}
                  for key in ('id', 'preset_id') if '{' + key + '}' in path]
        if filters:
            params.append({'name': 'search', 'in': 'query', 'schema': {'type': 'string'}})
            if path == '/lights':
                params.append({'name': 'online', 'in': 'query', 'schema': {'type': 'boolean'}})
        operation = {'operationId': name, 'summary': name.replace('_', ' ').capitalize(),
                     'description': 'Requires service-token scope: ' + scope,
                     'x-required-scope': scope, 'parameters': params,
                     'responses': {str(code): {'description': desc, 'content': {'application/json': {
                         'schema': {'type': 'object', 'additionalProperties': True}}}}
                         for code, desc in ((200, 'Success; commands report optimistic state'),
                                            (400, 'Invalid input'), (401, 'Invalid token'),
                                            (403, 'Missing scope'), (404, 'Not found or disabled'),
                                            (405, 'Method not allowed'), (409, 'Unavailable lights'))}}
        if body is not None:
            operation['requestBody'] = {'required': True, 'content': {'application/json': {'schema': deepcopy(body)}}}
        paths.setdefault(path, {})[method.lower()] = operation
    for resource in RESOURCES:
        name = resource.replace('-', '_')
        add('GET', '/' + resource, 'list_' + name, 'read', filters=True)
        add('GET', '/' + resource + '/{id}', 'get_' + name, 'read')
    add('GET', '/state', 'get_state', 'read')
    add('GET', '/capabilities', 'get_capabilities', 'read')
    add('GET', '/openapi.json', 'get_openapi', 'read')
    for operation in OPERATIONS:
        add(*operation)
    return {'openapi': '3.0.3', 'info': {'title': 'LIFX Personal API', 'version': '1.0.0'},
            'servers': [{'url': '/api/v1'}], 'paths': paths,
            'components': {'securitySchemes': {'serviceToken': {'type': 'http', 'scheme': 'bearer'}}},
            'security': [{'serviceToken': []}]}
