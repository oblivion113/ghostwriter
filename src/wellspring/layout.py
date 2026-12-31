from textual.geometry import Size


def uses_stacked_layout(size: Size) -> bool:
    """Require a landscape pane, accounting for cells taller than they are wide."""
    return size.width < 95 or size.width * 5 < size.height * 11
