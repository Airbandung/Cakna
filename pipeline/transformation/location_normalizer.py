from transformation.constant import KNOWN_LOCATIONS
from transformation.constant import MALAYSIA_STATES

def normalize_location(raw_location):

    location = raw_location.strip()


    # check known mapping first

    if location in KNOWN_LOCATIONS:
        return (
            location,
            KNOWN_LOCATIONS[location]
        )


    # existing comma logic

    if "," in location:

        parts = [
            x.strip()
            for x in location.split(",")
        ]

        city = parts[0]
        state = parts[-1]

        if state in MALAYSIA_STATES:
            return city,state


    return location, None