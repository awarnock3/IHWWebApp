"""
FITS file utilities for reading and displaying FITS headers.

Uses pure Python implementation to avoid CPU compatibility issues with
compiled astronomy libraries.

Supports both:
- Concatenated FITS files (.fit or .fits) with header and data
- Separate header files (.hdr) containing only the FITS header
"""


def _is_end_card(card):
    return card.rstrip(' ') == 'END'


def read_fits_header(file_path):
    """
    Read FITS header cards from a FITS file or separate .hdr header file.
    
    FITS headers consist of 80-byte fixed-length records (card images)
    arranged in 2880-byte blocks. Reading stops when the 'END' card is found.
    
    Args:
        file_path: Path to the FITS file (.fit/.fits) or header file (.hdr)
        
    Returns:
        List of 80-character card strings
        
    Raises:
        IOError: If file cannot be read
        ValueError: If file doesn't appear to be a valid FITS file/header
    """
    with open(file_path, 'rb') as f:
        return read_fits_header_stream(f)


def read_fits_header_stream(f):
    """Read FITS cards from an already-open binary stream."""
    cards = []

    try:
        # FITS headers are in 2880-byte blocks of 80-byte cards.
        while True:
            block = f.read(2880)
            if not block or len(block) < 2880:
                break

            for i in range(0, 2880, 80):
                card = block[i:i+80].decode('ascii', errors='replace')
                cards.append(card)

                if _is_end_card(card):
                    if not cards[0].startswith('SIMPLE'):
                        raise ValueError("File does not appear to be a valid FITS file")
                    return cards

        if cards:
            raise ValueError("FITS file appears incomplete (no END card found)")
        raise ValueError("File appears to be empty or not a FITS file")

    except UnicodeDecodeError as e:
        raise ValueError(f"File contains invalid ASCII in header: {e}")


def format_header_for_display(cards):
    """
    Format FITS header cards for HTML display.
    
    Args:
        cards: List of 80-character FITS card strings
        
    Returns:
        List of dictionaries with 'line_num' and 'text' keys
    """
    return [
        {
            'line_num': i + 1,
            'text': card.rstrip()  # Remove trailing spaces for display
        }
        for i, card in enumerate(cards)
    ]


def get_header_summary(cards):
    """
    Extract key information from FITS header for summary display.
    
    Args:
        cards: List of 80-character FITS card strings
        
    Returns:
        Dictionary with key header values
    """
    summary = {}
    
    for card in cards:
        if _is_end_card(card):
            break
            
        # Parse key=value cards
        if '=' in card:
            parts = card.split('=', 1)
            key = parts[0].strip()
            value_comment = parts[1]
            
            in_quotes = False
            quoted_value = value_comment.lstrip().startswith("'")
            i = 0
            while i < len(value_comment):
                char = value_comment[i]
                if char == "'" and quoted_value:
                    if in_quotes and value_comment[i:i+2] == "''":
                        i += 2
                        continue
                    in_quotes = not in_quotes
                elif char == '/' and not in_quotes:
                    break
                i += 1
            value = value_comment[:i].strip()

            if not in_quotes and len(value) >= 2 and value[0] == value[-1] == "'":
                value = value[1:-1].replace("''", "'").strip()
            
            summary[key] = value
    
    return summary
