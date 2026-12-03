"""All reading and writing of user data goes through these functions.

The website and the Claude connector both call them, so they always behave the same.
Every function takes the signed-in user and only ever touches that user's rows.
"""
