# apps/mock-data-generator/src/schema_parser.py
import os
import re
import json
from pathlib import Path
from typing import Dict, List, Any, Optional, Set
import logging

logger = logging.getLogger(__name__)

class SchemaParser:
    def __init__(self, schema_path: Optional[str] = None):
        """
        Initialize schema parser for Capitaldesk monorepo.
        
        Args:
            schema_path: Path to the Prisma schema file. 
                        Defaults to '../../../prisma/schema.prisma' relative to this file.
        """
        if schema_path is None:
            # Default to monorepo prisma schema
            current_dir = Path(__file__).parent  # src directory
            apps_dir = current_dir.parent.parent  # apps directory
            monorepo_root = apps_dir.parent.parent  # monorepo root
            self.schema_path = monorepo_root / 'prisma' / 'schema.prisma'
        else:
            self.schema_path = Path(schema_path)
        
        logger.info(f"Schema parser initialized with: {self.schema_path}")
        
        # Initialize schema sections
        self.schema_info = {
            'models': [],
            'enums': [],
            'datasource': {},
            'generator': {},
            'control_plane_models': [],  # Models for control plane
            'data_plane_models': [],     # Models for data plane
            'shared_models': []          # Models used by both
        }
        
        # Define which models belong to which plane
        self._init_model_categorization()
    
    def _init_model_categorization(self):
        """Initialize model categorization based on Capitaldesk architecture."""
        # Control plane models (global, workspace-level)
        self.control_plane_identifiers = {
            'workspace', 'user', 'workspacemembership', 'workspaceinvitation',
            'auditlog', 'gmailaccount', 'mfaconfiguration', 'workspacerole',
            'rolepermission', 'permission'
        }
        
        # Data plane models (tenant-specific)
        self.data_plane_identifiers = {
            'contact', 'lead', 'deal', 'pipeline', 'pipelinestage',
            'activity', 'note', 'task', 'email', 'emailthread',
            'document', 'merchant', 'loanapplication', 'transaction'
        }
        
        # Shared models (could be in both)
        self.shared_identifiers = {
            'attachment', 'tag', 'comment', 'notification'
        }
    
    def parse_schema(self) -> Dict[str, Any]:
        """
        Parse the Prisma schema file.
        
        Returns:
            Dictionary containing parsed schema information
        """
        if not self.schema_path.exists():
            logger.error(f"Schema file not found: {self.schema_path}")
            return self.schema_info
        
        try:
            with open(self.schema_path, 'r') as f:
                content = f.read()
            
            logger.info(f"Parsing schema from {self.schema_path.name}")
            
            # Remove comments
            content = self._remove_comments(content)
            
            # Parse different sections
            self.schema_info['datasource'] = self._parse_datasource(content)
            self.schema_info['generator'] = self._parse_generator(content)
            self.schema_info['models'] = self._parse_models(content)
            self.schema_info['enums'] = self._parse_enums(content)
            
            # Categorize models
            self._categorize_models()
            
            logger.info(f"Parsed {len(self.schema_info['models'])} total models")
            logger.info(f"Control plane models: {len(self.schema_info['control_plane_models'])}")
            logger.info(f"Data plane models: {len(self.schema_info['data_plane_models'])}")
            logger.info(f"Shared models: {len(self.schema_info['shared_models'])}")
            logger.info(f"Enums: {len(self.schema_info['enums'])}")
            
        except Exception as e:
            logger.error(f"Error parsing schema: {e}")
            
        return self.schema_info
    
    def _categorize_models(self):
        """Categorize models into control plane, data plane, and shared."""
        for model in self.schema_info['models']:
            model_name_lower = model['name'].lower()
            
            if model_name_lower in self.control_plane_identifiers:
                model['plane'] = 'control_plane'
                self.schema_info['control_plane_models'].append(model)
            elif model_name_lower in self.data_plane_identifiers:
                model['plane'] = 'data_plane'
                self.schema_info['data_plane_models'].append(model)
            elif model_name_lower in self.shared_identifiers:
                model['plane'] = 'shared'
                self.schema_info['shared_models'].append(model)
            else:
                # Auto-categorize based on field analysis
                plane = self._auto_categorize_model(model)
                model['plane'] = plane
                if plane == 'control_plane':
                    self.schema_info['control_plane_models'].append(model)
                elif plane == 'data_plane':
                    self.schema_info['data_plane_models'].append(model)
                else:
                    self.schema_info['shared_models'].append(model)
    
    def _auto_categorize_model(self, model: Dict[str, Any]) -> str:
        """Automatically categorize model based on its fields."""
        model_name = model['name'].lower()
        
        # Check for workspace_id field (common in data plane)
        for field in model['fields']:
            field_name = field['name'].lower()
            if 'workspace' in field_name and ('id' in field_name or field_name == 'workspaceid'):
                return 'data_plane'
            
            # Check for user_id (could be either)
            if 'user' in field_name and ('id' in field_name or field_name == 'userid'):
                # Check if it's a control plane model
                if any(keyword in model_name for keyword in ['audit', 'log', 'config', 'role', 'permission']):
                    return 'control_plane'
                return 'data_plane'
        
        # Default based on name patterns
        if any(keyword in model_name for keyword in ['log', 'audit', 'config', 'role', 'permission', 'invitation']):
            return 'control_plane'
        elif any(keyword in model_name for keyword in ['contact', 'lead', 'deal', 'pipeline', 'activity', 'note']):
            return 'data_plane'
        
        return 'shared'
    
    def _remove_comments(self, content: str) -> str:
        """Remove both single-line and multi-line comments from Prisma schema."""
        # Remove multi-line comments (/* ... */)
        content = re.sub(r'/\*.*?\*/', '', content, flags=re.DOTALL)
        # Remove single-line comments (// ...)
        content = re.sub(r'//.*$', '', content, flags=re.MULTILINE)
        return content
    
    def _parse_datasource(self, content: str) -> Dict[str, str]:
        """Parse datasource block from Prisma schema."""
        datasource = {}
        datasource_match = re.search(
            r'datasource\s+(\w+)\s*\{([^}]+)\}',
            content,
            re.DOTALL
        )
        
        if datasource_match:
            ds_content = datasource_match.group(2)
            # Parse provider
            provider_match = re.search(r'provider\s*=\s*["\']([^"\']+)["\']', ds_content)
            if provider_match:
                datasource['provider'] = provider_match.group(1)
            
            # Parse url
            url_match = re.search(r'url\s*=\s*["\']([^"\']+)["\']', ds_content)
            if url_match:
                datasource['url'] = url_match.group(1)
            
            # Parse other properties
            for prop in ['shadowDatabaseUrl', 'extensions']:
                prop_match = re.search(f'{prop}\\s*=\\s*["\']([^"\']+)["\']', ds_content)
                if prop_match:
                    datasource[prop] = prop_match.group(1)
        
        return datasource
    
    def _parse_generator(self, content: str) -> Dict[str, str]:
        """Parse generator block from Prisma schema."""
        generator = {}
        generator_match = re.search(
            r'generator\s+(\w+)\s*\{([^}]+)\}',
            content,
            re.DOTALL
        )
        
        if generator_match:
            gen_content = generator_match.group(2)
            # Parse provider
            provider_match = re.search(r'provider\s*=\s*["\']([^"\']+)["\']', gen_content)
            if provider_match:
                generator['provider'] = provider_match.group(1)
            
            # Parse output
            output_match = re.search(r'output\s*=\s*["\']([^"\']+)["\']', gen_content)
            if output_match:
                generator['output'] = output_match.group(1)
            
            # Parse other properties
            for prop in ['binaryTargets', 'previewFeatures']:
                prop_match = re.search(f'{prop}\\s*=\\s*\\[([^\\]]+)\\]', gen_content)
                if prop_match:
                    generator[prop] = [p.strip().strip('"\'') for p in prop_match.group(1).split(',')]
        
        return generator
    
    def _parse_models(self, content: str) -> List[Dict[str, Any]]:
        """Parse model definitions from Prisma schema."""
        models = []
        
        # Find all model blocks
        model_pattern = r'model\s+(\w+)\s*\{([^}]+(?:\{[^}]*\}[^}]*)*)\}'
        model_matches = re.finditer(model_pattern, content, re.DOTALL)
        
        for match in model_matches:
            model_name = match.group(1)
            model_content = match.group(2)
            
            model = {
                'name': model_name,
                'fields': [],
                'primary_key': None,
                'unique_constraints': [],
                'indexes': [],
                'relations': [],
                'attributes': []
            }
            
            # Parse fields
            field_lines = model_content.strip().split('\n')
            for line in field_lines:
                line = line.strip()
                if not line:
                    continue
                
                # Skip model-level attributes for now (handled separately)
                if line.startswith('@@'):
                    continue
                
                # Parse field definition
                field_match = re.match(r'(\w+)\s+(\S+)(?:\s*(\[.*?\])?)?(?:\s+//.*)?', line)
                if field_match:
                    field_name = field_match.group(1)
                    field_type = field_match.group(2)
                    field_modifiers = field_match.group(3) or ''
                    
                    field_info = {
                        'name': field_name,
                        'type': field_type,
                        'is_id': '@id' in line,
                        'is_unique': '@unique' in line,
                        'is_required': '?' not in field_modifiers and '[]' not in field_modifiers,
                        'is_list': '[]' in field_modifiers,
                        'is_updated_at': '@updatedAt' in line,
                        'default': self._extract_default_value(line),
                        'relation': self._extract_relation(line),
                        'raw_line': line
                    }
                    
                    # Check for implicit ID
                    if field_name.lower() == 'id' and field_type in ['String', 'Int', 'BigInt']:
                        field_info['is_id'] = True
                    
                    if field_info['is_id']:
                        model['primary_key'] = field_name
                    
                    # Check if it's a relation field
                    if field_info['relation']:
                        model['relations'].append({
                            'field': field_name,
                            'related_model': field_type,
                            'relation_info': field_info['relation']
                        })
                    
                    model['fields'].append(field_info)
            
            # Parse model-level attributes (@@index, @@unique, @@map, etc.)
            attr_pattern = r'@@(\w+)(?:\((.*?)\))?'
            attr_matches = re.finditer(attr_pattern, model_content, re.DOTALL)
            
            for attr_match in attr_matches:
                attr_type = attr_match.group(1)
                attr_params = attr_match.group(2) or ''
                
                attr_info = {
                    'type': attr_type,
                    'params': attr_params
                }
                
                model['attributes'].append(attr_info)
                
                if attr_type == 'unique':
                    # Parse unique constraint fields
                    unique_fields = re.findall(r'\[([^\]]+)\]', attr_params)
                    if unique_fields:
                        fields_list = [field.strip() for field in unique_fields[0].split(',')]
                        model['unique_constraints'].append(fields_list)
                elif attr_type == 'index':
                    # Parse index fields
                    index_fields = re.findall(r'\[([^\]]+)\]', attr_params)
                    if index_fields:
                        fields_list = [field.strip() for field in index_fields[0].split(',')]
                        model['indexes'].append(fields_list)
                elif attr_type == 'map':
                    # Parse table mapping
                    map_match = re.search(r'\(["\']([^"\']+)["\']\)', attr_params)
                    if map_match:
                        model['table_name'] = map_match.group(1)
            
            models.append(model)
        
        return models
    
    def _parse_enums(self, content: str) -> List[Dict[str, Any]]:
        """Parse enum definitions from Prisma schema."""
        enums = []
        
        enum_pattern = r'enum\s+(\w+)\s*\{([^}]+)\}'
        enum_matches = re.finditer(enum_pattern, content, re.DOTALL)
        
        for match in enum_matches:
            enum_name = match.group(1)
            enum_content = match.group(2)
            
            enum = {
                'name': enum_name,
                'values': [],
                'model_usage': []  # Which models use this enum
            }
            
            # Parse enum values
            for line in enum_content.strip().split('\n'):
                value = line.strip()
                if value and not value.startswith('//'):
                    # Remove comments and trailing commas
                    value = re.sub(r'//.*', '', value).strip().rstrip(',')
                    if value:
                        enum['values'].append(value)
            
            enums.append(enum)
        
        # Find which models use each enum
        for enum in enums:
            enum_name = enum['name']
            # This would be populated by analyzing model fields
            # For now, we'll leave it empty
        
        return enums
    
    def _extract_default_value(self, line: str) -> Optional[str]:
        """Extract default value from field definition."""
        default_match = re.search(r'@default\(([^)]+)\)', line)
        if default_match:
            default_value = default_match.group(1)
            # Remove surrounding quotes for string values
            if (default_value.startswith('"') and default_value.endswith('"')) or \
               (default_value.startswith("'") and default_value.endswith("'")):
                default_value = default_value[1:-1]
            return default_value
        return None
    
    def _extract_relation(self, line: str) -> Optional[Dict[str, Any]]:
        """Extract relation information from field definition."""
        relation_match = re.search(r'@relation\(([^)]+)\)', line)
        if relation_match:
            relation_params = relation_match.group(1)
            relation = {}
            
            # Parse relation name
            name_match = re.search(r'name:\s*["\']([^"\']+)["\']', relation_params)
            if name_match:
                relation['name'] = name_match.group(1)
            
            # Parse fields
            fields_match = re.search(r'fields:\s*\[([^\]]+)\]', relation_params)
            if fields_match:
                relation['fields'] = [f.strip() for f in fields_match.group(1).split(',')]
            
            # Parse references
            references_match = re.search(r'references:\s*\[([^\]]+)\]', relation_params)
            if references_match:
                relation['references'] = [r.strip() for r in references_match.group(1).split(',')]
            
            # Parse onDelete and onUpdate
            for action in ['onDelete', 'onUpdate']:
                action_match = re.search(f'{action}:\\s*(\\w+)', relation_params)
                if action_match:
                    relation[action] = action_match.group(1)
            
            return relation
        return None
    
    def get_models_for_plane(self, plane: str) -> List[Dict[str, Any]]:
        """Get models for a specific plane (control_plane, data_plane, shared)."""
        if plane == 'control_plane':
            return self.schema_info['control_plane_models']
        elif plane == 'data_plane':
            return self.schema_info['data_plane_models']
        elif plane == 'shared':
            return self.schema_info['shared_models']
        else:
            return []
    
    def get_model_by_name(self, model_name: str) -> Optional[Dict[str, Any]]:
        """Get a specific model by name."""
        for model in self.schema_info['models']:
            if model['name'].lower() == model_name.lower():
                return model
        return None
    
    def generate_insert_statements(self, model: Dict[str, Any], count: int = 1) -> List[str]:
        """Generate mock INSERT statements for a model."""
        import uuid
        from faker import Faker
        from datetime import datetime, timedelta
        
        fake = Faker()
        statements = []
        
        for i in range(count):
            values = []
            placeholders = []
            
            for field in model['fields']:
                if field['is_id'] and field['type'] == 'String':
                    values.append(str(uuid.uuid4()))
                    placeholders.append('%s')
                elif field['name'] in ['createdAt', 'created_at', 'created']:
                    values.append(datetime.now())
                    placeholders.append('%s')
                elif field['name'] in ['updatedAt', 'updated_at', 'updated']:
                    values.append(datetime.now())
                    placeholders.append('%s')
                elif field['type'] == 'String':
                    # Generate appropriate string based on field name
                    if 'email' in field['name'].lower():
                        values.append(fake.email())
                    elif 'name' in field['name'].lower():
                        if 'first' in field['name'].lower():
                            values.append(fake.first_name())
                        elif 'last' in field['name'].lower():
                            values.append(fake.last_name())
                        else:
                            values.append(fake.name())
                    elif 'title' in field['name'].lower():
                        values.append(fake.sentence(nb_words=3))
                    elif 'description' in field['name'].lower():
                        values.append(fake.paragraph())
                    else:
                        values.append(fake.word())
                elif field['type'] == 'Int':
                    values.append(fake.random_int(min=1, max=1000))
                elif field['type'] == 'Boolean':
                    values.append(fake.boolean())
                elif field['type'] == 'DateTime':
                    values.append(fake.date_time_this_year())
                elif field['type'] == 'Float' or field['type'] == 'Decimal':
                    values.append(round(fake.random_number(digits=5), 2))
                else:
                    # Default fallback
                    values.append(None)
                    placeholders.append('NULL')
            
            table_name = model.get('table_name', model['name'])
            columns = ', '.join([field['name'] for field in model['fields']])
            placeholder_str = ', '.join(placeholders)
            
            statement = f"INSERT INTO {table_name} ({columns}) VALUES ({placeholder_str})"
            statements.append((statement, values))
        
        return statements


# Example usage and testing
if __name__ == '__main__':
    parser = SchemaParser()
    schema_info = parser.parse_schema()
    
    print(f"Schema parsed successfully!")
    print(f"Total models: {len(schema_info['models'])}")
    print(f"Control plane models: {len(schema_info['control_plane_models'])}")
    print(f"Data plane models: {len(schema_info['data_plane_models'])}")
    print(f"Shared models: {len(schema_info['shared_models'])}")
    
    # Print control plane models
    print("\nControl Plane Models:")
    for model in schema_info['control_plane_models']:
        print(f"  - {model['name']}")
    
    # Print data plane models  
    print("\nData Plane Models:")
    for model in schema_info['data_plane_models']:
        print(f"  - {model['name']}")
    
    # Print first model details as example
    if schema_info['models']:
        first_model = schema_info['models'][0]
        print(f"\nExample model: {first_model['name']}")
        print(f"  Fields: {[f['name'] for f in first_model['fields']]}")
        print(f"  Primary key: {first_model['primary_key']}")
        print(f"  Plane: {first_model.get('plane', 'unknown')}")