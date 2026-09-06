import ipaddress
import socket
from urllib.parse import urlparse

def is_valid_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https'):
            return False
            
        hostname = parsed.hostname
        if not hostname:
            return False
            
        # Explicitly cover IPv6, 0.0.0.0, localhost, and *.local
        if hostname == '0.0.0.0' or hostname == 'localhost' or hostname.endswith('.local'):
            return False
            
        if ':' in hostname: # IPv6
            try:
                ip = ipaddress.IPv6Address(hostname.strip('[]'))
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
                    return False
            except ValueError:
                return False
                
        return True
    except Exception:
        return False

def resolve_and_validate_ip(hostname: str) -> bool:
    """
    Resolves the DNS of a hostname and checks the resulting IP against the private IP blocklist.
    Returns True if the IP is public and valid, False if it's private/internal or cannot be resolved.
    """
    try:
        if hostname == '0.0.0.0' or hostname == 'localhost' or hostname.endswith('.local'):
            return False

        ip_str = socket.gethostbyname(hostname)
        ip = ipaddress.ip_address(ip_str)
        
        # Check against private IP blocklist
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return False
            
        # Additional block for 169.254.x.x (AWS metadata) if not caught by link_local
        if ip_str.startswith('169.254.'):
            return False
            
        return True
    except (socket.gaierror, ValueError):
        return False
