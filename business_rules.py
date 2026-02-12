BUSINESS_RULES = {
    'lead_to_deal_conversion_rate': 0.10,
    'deal_progression_days': (1, 5),
    'deal_renewal_rate': 0.20,
    'renewal_minimum_gap_weeks': 5,
    'renewal_timing': 'end_of_term',
    
    'workspaces': 3,
    'users_per_workspace': (3, 8),
    'merchants_per_workspace': (5, 15),
    'leads_per_merchant': (2, 8),
    
    # Status probabilities
    'lead_status_distribution': {
        'new': 0.3,
        'contacted': 0.25,
        'qualified': 0.2,
        'proposal': 0.15,
        'negotiation': 0.1
    },
    'deal_status_distribution': {
        'prospecting': 0.25,
        'discovery': 0.2,
        'proposal': 0.2,
        'negotiation': 0.15,
        'closed_won': 0.1,
        'closed_lost': 0.1
    }
}