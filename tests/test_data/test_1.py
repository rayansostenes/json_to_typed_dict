from typing import Literal, TypedDict


class RootDict(TypedDict):
    limit: int
    price: int
    value: Literal['']
    excess: Literal['No', 'Yes']
    coverage: Literal['do', 'epli', 'fiduciary']
    retention: int
    bundled_with: Literal['mpl', 'crm', 'epli', 'Other']

RootType = list[RootDict]
