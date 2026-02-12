#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

# Add src to path
sys.path.append(str(Path(__file__).parent.parent / 'src'))

from database_connector import DatabaseConnector
from schema_parser import SchemaParser
from business_rules import BUSINESS_RULES
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def main():
    parser = argparse.ArgumentParser(description='Seed mock data for Capitaldesk')
    parser.add_argument('--local', action='store_true', 
                       help='Use local Docker setup')
    parser.add_argument('--control-plane-db', 
                       help='Control plane database URL')
    parser.add_argument('--data-plane-dbs', 
                       help='Comma-separated tenant database URLs')
    parser.add_argument('--workspace-ids', 
                       help='Comma-separated workspace IDs')
    parser.add_argument('--dry-run', action='store_true',
                       help='Preview without making changes')
    
    args = parser.parse_args()
    
    logger.info("Starting mock data generation...")
    logger.info(f"Business rules: {BUSINESS_RULES}")
    
    # Initialize database connector and schema parser
    connector = DatabaseConnector(env='local' if args.local else 'production')
    schema_parser = SchemaParser()
    
    # Parse the schema
    schema_info = schema_parser.parse_schema()
    
    if args.dry_run:
        logger.info("DRY RUN: No changes will be made")
        # Show what would be created
        print_summary(BUSINESS_RULES, schema_info)
        return
    
    # Load data
    if args.local:
        load_local_data(connector, schema_info)
    else:
        load_production_data(connector, args)
    
    logger.info("Data generation complete!")

def load_local_data(connector, schema_info):
    """Load data into local Docker databases using schema information"""
    logger.info("Loading data into local Docker setup...")
    
    try:
        # Connect to control plane database
        cp_conn = connector.get_connection('control_plane')
        cp_cursor = cp_conn.cursor()
        
        logger.info("Connected to control plane database")
        
        # Create tables if they don't exist in control plane using schema
        create_tables_from_schema(cp_cursor, schema_info, 'control_plane')
        
        # Generate and insert control plane data
        workspace_ids = generate_control_plane_data(cp_cursor, schema_info)
        
        cp_conn.commit()
        logger.info(f"Created {len(workspace_ids)} workspaces in control plane")
        
        # For each workspace, create data in respective data plane database
        for i, workspace_id in enumerate(workspace_ids):
            # Determine which data plane database to use based on workspace
            # This is a simple round-robin assignment
            db_names = ['global', 'dp_shared', 'dp_enterprise']
            db_name = db_names[i % len(db_names)]
            
            logger.info(f"Creating data for workspace {workspace_id} in {db_name} database")
            
            # Connect to the appropriate data plane database
            try:
                dp_conn = connector.get_connection(db_name)
                dp_cursor = dp_conn.cursor()
                
                # Create tables in data plane using schema
                create_tables_from_schema(dp_cursor, schema_info, 'data_plane')
                
                # Generate workspace-specific data
                generate_data_plane_data(dp_cursor, workspace_id, schema_info)
                
                dp_conn.commit()
                logger.info(f"Successfully created data for workspace {workspace_id}")
                
            except Exception as e:
                logger.error(f"Failed to create data for workspace {workspace_id} in {db_name}: {e}")
        
        # Close all connections
        connector.close_all()
        
    except Exception as e:
        logger.error(f"Error loading local data: {e}")
        raise

def create_tables_from_schema(cursor, schema_info, plane: str):
    """Create tables based on schema for a specific plane"""
    logger.info(f"Creating tables for {plane} plane...")
    
    # Get models for this plane
    if plane == 'control_plane':
        models = schema_info['control_plane_models']
    elif plane == 'data_plane':
        models = schema_info['data_plane_models']
    else:
        models = []
    
    for model in models:
        create_table_from_model(cursor, model)
    
    logger.info(f"Created tables for {len(models)} models in {plane} plane")

def create_table_from_model(cursor, model):
    """Create a single table from a model definition"""
    table_name = model.get('table_name', model['name'])
    
    # Build column definitions
    columns = []
    for field in model['fields']:
        column_def = build_column_definition(field)
        columns.append(column_def)
    
    # Build primary key constraint
    if model['primary_key']:
        columns.append(f"PRIMARY KEY ({model['primary_key']})")
    
    # Build unique constraints
    for unique_fields in model['unique_constraints']:
        if unique_fields:
            constraint_fields = ', '.join(unique_fields)
            columns.append(f"UNIQUE ({constraint_fields})")
    
    # Create table SQL
    sql = f"CREATE TABLE IF NOT EXISTS {table_name} (\n"
    sql += ',\n'.join(f"  {col}" for col in columns)
    sql += "\n);"
    
    try:
        cursor.execute(sql)
        logger.debug(f"Created/verified table: {table_name}")
    except Exception as e:
        logger.error(f"Error creating table {table_name}: {e}")
        logger.debug(f"SQL: {sql}")

def build_column_definition(field):
    """Build SQL column definition from field info"""
    # Map Prisma types to SQL types
    type_map = {
        'String': 'VARCHAR(255)',
        'Int': 'INTEGER',
        'BigInt': 'BIGINT',
        'Float': 'DECIMAL(10,2)',
        'Decimal': 'DECIMAL(10,2)',
        'Boolean': 'BOOLEAN',
        'DateTime': 'TIMESTAMP',
        'Json': 'JSONB',
        'Bytes': 'BYTEA',
    }
    
    sql_type = type_map.get(field['type'], 'VARCHAR(255)')
    
    # Handle arrays
    if field['is_list']:
        sql_type = f"{sql_type}[]"
    
    column_def = f"{field['name']} {sql_type}"
    
    # Add constraints
    if field['is_required'] and not field['is_id']:
        column_def += " NOT NULL"
    
    if field['default']:
        default_value = format_default_value(field['default'], field['type'])
        column_def += f" DEFAULT {default_value}"
    
    if field['is_unique'] and not field['is_id']:
        column_def += " UNIQUE"
    
    return column_def

def format_default_value(default_value, field_type):
    """Format default value for SQL"""
    if field_type == 'String' or field_type == 'DateTime':
        return f"'{default_value}'"
    elif field_type == 'Boolean':
        return 'TRUE' if default_value.lower() == 'true' else 'FALSE'
    elif default_value.lower() == 'now()' or default_value.lower() == 'current_timestamp':
        return 'CURRENT_TIMESTAMP'
    elif default_value.lower() == 'uuid_generate_v4()':
        return 'gen_random_uuid()'
    else:
        return default_value

def generate_control_plane_data(cursor, schema_info):
    """Generate control plane data using schema information"""
    import uuid
    from faker import Faker
    
    fake = Faker()
    workspace_ids = []
    
    # Find workspace model
    workspace_model = None
    for model in schema_info['control_plane_models']:
        if model['name'].lower() == 'workspace':
            workspace_model = model
            break
    
    if not workspace_model:
        logger.warning("No workspace model found in schema")
        # Fall back to hardcoded approach
        return generate_control_plane_data_fallback(cursor)
    
    # Generate workspaces
    for i in range(BUSINESS_RULES['workspaces']):
        workspace_id = str(uuid.uuid4())
        workspace_name = f"Workspace {i+1}"
        workspace_slug = f"workspace-{i+1}"
        
        # Build INSERT statement based on schema
        fields = []
        values = []
        
        for field in workspace_model['fields']:
            if field['name'].lower() == 'id':
                fields.append('id')
                values.append(workspace_id)
            elif field['name'].lower() in ['name', 'title']:
                fields.append(field['name'])
                values.append(workspace_name)
            elif field['name'].lower() == 'slug':
                fields.append('slug')
                values.append(workspace_slug)
            elif field['name'].lower() in ['createdat', 'created_at']:
                fields.append(field['name'])
                values.append('NOW()')
            elif field['name'].lower() in ['updatedat', 'updated_at']:
                fields.append(field['name'])
                values.append('NOW()')
        
        if fields:
            placeholders = ['%s'] * len(values)
            sql = f"INSERT INTO {workspace_model.get('table_name', 'workspace')} ({', '.join(fields)}) VALUES ({', '.join(placeholders)}) ON CONFLICT DO NOTHING"
            cursor.execute(sql, values)
        
        workspace_ids.append(workspace_id)
        
        # Generate users for this workspace
        generate_users_for_workspace(cursor, schema_info, workspace_id)
    
    return workspace_ids

def generate_control_plane_data_fallback(cursor):
    """Fallback method if schema parsing fails"""
    import uuid
    from faker import Faker
    
    fake = Faker()
    workspace_ids = []
    
    # Generate workspaces (fallback to hardcoded)
    for i in range(BUSINESS_RULES['workspaces']):
        workspace_id = str(uuid.uuid4())
        workspace_name = f"Workspace {i+1}"
        workspace_slug = f"workspace-{i+1}"
        
        cursor.execute(
            "INSERT INTO workspaces (id, name, slug, created_at, updated_at) VALUES (%s, %s, %s, NOW(), NOW()) ON CONFLICT DO NOTHING",
            (workspace_id, workspace_name, workspace_slug)
        )
        workspace_ids.append(workspace_id)
        
        # Generate users for this workspace
        for j in range(BUSINESS_RULES['users_per_workspace']):
            user_id = str(uuid.uuid4())
            email = fake.email()
            first_name = fake.first_name()
            last_name = fake.last_name()
            role = 'admin' if j == 0 else 'user'
            
            cursor.execute(
                "INSERT INTO users (id, workspace_id, email, first_name, last_name, role, created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW()) ON CONFLICT DO NOTHING",
                (user_id, workspace_id, email, first_name, last_name, role)
            )
    
    return workspace_ids

def generate_users_for_workspace(cursor, schema_info, workspace_id):
    """Generate users for a workspace using schema information"""
    import uuid
    from faker import Faker
    
    fake = Faker()
    
    # Find user model
    user_model = None
    for model in schema_info['control_plane_models']:
        if model['name'].lower() == 'user':
            user_model = model
            break
    
    if not user_model:
        logger.warning("No user model found in schema")
        # Fall back to hardcoded approach
        for j in range(BUSINESS_RULES['users_per_workspace']):
            user_id = str(uuid.uuid4())
            email = fake.email()
            first_name = fake.first_name()
            last_name = fake.last_name()
            role = 'admin' if j == 0 else 'user'
            
            cursor.execute(
                "INSERT INTO users (id, workspace_id, email, first_name, last_name, role, created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW()) ON CONFLICT DO NOTHING",
                (user_id, workspace_id, email, first_name, last_name, role)
            )
        return
    
    # Generate users using schema
    for j in range(BUSINESS_RULES['users_per_workspace']):
        user_id = str(uuid.uuid4())
        email = fake.email()
        first_name = fake.first_name()
        last_name = fake.last_name()
        role = 'admin' if j == 0 else 'user'
        
        # Build INSERT statement based on schema
        fields = []
        values = []
        
        for field in user_model['fields']:
            if field['name'].lower() == 'id':
                fields.append('id')
                values.append(user_id)
            elif field['name'].lower() in ['workspaceid', 'workspace_id']:
                fields.append(field['name'])
                values.append(workspace_id)
            elif field['name'].lower() == 'email':
                fields.append('email')
                values.append(email)
            elif field['name'].lower() in ['firstname', 'first_name']:
                fields.append(field['name'])
                values.append(first_name)
            elif field['name'].lower() in ['lastname', 'last_name']:
                fields.append(field['name'])
                values.append(last_name)
            elif field['name'].lower() == 'role':
                fields.append('role')
                values.append(role)
            elif field['name'].lower() in ['createdat', 'created_at']:
                fields.append(field['name'])
                values.append('NOW()')
            elif field['name'].lower() in ['updatedat', 'updated_at']:
                fields.append(field['name'])
                values.append('NOW()')
        
        if fields:
            placeholders = ['%s'] * len(values)
            sql = f"INSERT INTO {user_model.get('table_name', 'user')} ({', '.join(fields)}) VALUES ({', '.join(placeholders)}) ON CONFLICT DO NOTHING"
            cursor.execute(sql, values)

def generate_data_plane_data(cursor, workspace_id, schema_info):
    """Generate data plane data for a specific workspace using schema"""
    import uuid
    from faker import Faker
    import random
    from datetime import datetime, timedelta
    
    fake = Faker()
    
    # Get data plane models
    dp_models = schema_info['data_plane_models']
    
    # We'll generate data for a subset of models
    target_models = ['contact', 'lead', 'deal', 'merchant', 'pipeline']
    
    for model in dp_models:
        model_name_lower = model['name'].lower()
        
        if model_name_lower not in target_models:
            continue
        
        logger.info(f"Generating data for {model['name']} in workspace {workspace_id}")
        
        # Determine how many records to create
        if model_name_lower == 'merchant':
            count = BUSINESS_RULES['merchants_per_workspace']
        elif model_name_lower == 'lead':
            count = BUSINESS_RULES['merchants_per_workspace'] * BUSINESS_RULES['leads_per_merchant']
        elif model_name_lower == 'deal':
            lead_count = BUSINESS_RULES['merchants_per_workspace'] * BUSINESS_RULES['leads_per_merchant']
            count = int(lead_count * BUSINESS_RULES['lead_to_deal_conversion_rate'])
        else:
            count = 5  # Default
        
        # Generate data for this model
        for i in range(count):
            generate_record_for_model(cursor, model, workspace_id, i, count)
    
    logger.info(f"Generated data plane data for workspace {workspace_id}")

def generate_record_for_model(cursor, model, workspace_id, index, total):
    """Generate a single record for a model"""
    import uuid
    from faker import Faker
    import random
    
    fake = Faker()
    table_name = model.get('table_name', model['name'])
    
    # Build field values
    fields = []
    values = []
    
    for field in model['fields']:
        field_name = field['name']
        field_type = field['type']
        
        # Handle special fields
        if field['is_id'] and field_type == 'String':
            fields.append(field_name)
            values.append(str(uuid.uuid4()))
        elif field_name.lower() in ['workspaceid', 'workspace_id']:
            fields.append(field_name)
            values.append(workspace_id)
        elif field_name.lower() in ['createdat', 'created_at', 'createdat', 'created']:
            fields.append(field_name)
            values.append('NOW()')
        elif field_name.lower() in ['updatedat', 'updated_at', 'updatedat', 'updated']:
            fields.append(field_name)
            values.append('NOW()')
        elif field_type == 'String':
            # Generate appropriate string based on field name
            value = generate_string_value(field_name, fake)
            if value is not None:
                fields.append(field_name)
                values.append(value)
        elif field_type == 'Int' or field_type == 'BigInt':
            fields.append(field_name)
            values.append(random.randint(1, 1000))
        elif field_type == 'Float' or field_type == 'Decimal':
            fields.append(field_name)
            values.append(round(random.uniform(1000, 100000), 2))
        elif field_type == 'Boolean':
            fields.append(field_name)
            values.append(random.choice([True, False]))
        elif field_type == 'DateTime':
            fields.append(field_name)
            values.append(fake.date_time_this_year())
    
    # Insert the record
    if fields:
        # Convert values to placeholders
        placeholders = []
        sql_values = []
        
        for value in values:
            if isinstance(value, str) and value.startswith('NOW()'):
                placeholders.append(value)  # Function call, not parameter
                sql_values.append(None)
            else:
                placeholders.append('%s')
                sql_values.append(value)
        
        # Filter out None values for function calls
        final_values = [v for v in sql_values if v is not None]
        
        sql = f"INSERT INTO {table_name} ({', '.join(fields)}) VALUES ({', '.join(placeholders)}) ON CONFLICT DO NOTHING"
        cursor.execute(sql, final_values)

def generate_string_value(field_name, faker):
    """Generate appropriate string value based on field name"""
    field_lower = field_name.lower()
    
    if 'email' in field_lower:
        return faker.email()
    elif 'name' in field_lower:
        if 'first' in field_lower:
            return faker.first_name()
        elif 'last' in field_lower:
            return faker.last_name()
        elif 'company' in field_lower or 'business' in field_lower:
            return faker.company()
        else:
            return faker.name()
    elif 'title' in field_lower:
        return faker.sentence(nb_words=3)
    elif 'description' in field_lower:
        return faker.paragraph()
    elif 'phone' in field_lower:
        return faker.phone_number()
    elif 'address' in field_lower:
        return faker.address()
    elif 'city' in field_lower:
        return faker.city()
    elif 'state' in field_lower:
        return faker.state()
    elif 'country' in field_lower:
        return faker.country()
    elif 'zip' in field_lower or 'postal' in field_lower:
        return faker.zipcode()
    elif 'status' in field_lower:
        return random.choice(['active', 'inactive', 'pending', 'completed'])
    elif 'type' in field_lower:
        return random.choice(['type_a', 'type_b', 'type_c'])
    else:
        return faker.word()

def load_production_data(connector, args):
    """Load data into production databases"""
    logger.info("Loading data into production setup...")
    # This would be implemented for production deployment
    # You would use the command line arguments for specific databases
    raise NotImplementedError("Production data loading not yet implemented")

def print_summary(rules, schema_info=None):
    """Print summary of what will be created"""
    print(f"Workspaces: {rules['workspaces']}")
    print(f"Users per workspace: {rules['users_per_workspace']}")
    print(f"Merchants per workspace: {rules['merchants_per_workspace']}")
    print(f"Leads per merchant: {rules['leads_per_merchant']}")
    print(f"Lead to deal conversion: {rules['lead_to_deal_conversion_rate']*100}%")
    
    if schema_info:
        print(f"\nSCHEMA INFORMATION:")
        print(f"  Control plane models: {len(schema_info['control_plane_models'])}")
        print(f"  Data plane models: {len(schema_info['data_plane_models'])}")
        print(f"  Total models: {len(schema_info['models'])}")
    
    # Calculate totals
    total_users = rules['workspaces'] * rules['users_per_workspace']
    total_merchants = rules['workspaces'] * rules['merchants_per_workspace']
    total_leads = total_merchants * rules['leads_per_merchant']
    estimated_deals = int(total_leads * rules['lead_to_deal_conversion_rate'])
    
    print(f"\nTOTALS:")
    print(f"  Total Users: {total_users}")
    print(f"  Total Merchants: {total_merchants}")
    print(f"  Total Leads: {total_leads}")
    print(f"  Estimated Deals: {estimated_deals}")
  

if __name__ == '__main__':
    main()