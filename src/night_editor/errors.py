"""What can go wrong in a way we can explain. The text is always fit to be shown, to the user and to the model."""


class NightEditorError(Exception):
    """Something we know the reason of. It never carries a permission or an address with one."""
