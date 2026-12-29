"""Every GraphQL document this adapter sends. tools/schema.py checks each one against Shopify's published schema."""

MONEY = "{ shopMoney { amount currencyCode } }"

SHOP = """query Shop {
  shop { name myshopifyDomain currencyCode ianaTimezone taxesIncluded }
  currentAppInstallation { accessScopes { handle } }
}"""

LOCATIONS = """query Locations($first: Int!, $after: String) {
  locations(first: $first, after: $after) {
    nodes { id name isActive fulfillsOnlineOrders }
    pageInfo { hasNextPage endCursor }
  }
}"""

# ---------- orders ----------

_ORDER = """id name createdAt processedAt cancelledAt closedAt test note tags
      displayFinancialStatus displayFulfillmentStatus
      totalPriceSet { shopMoney { amount currencyCode } }
      shippingLine { title }"""

_LINE = """id title variantTitle sku quantity currentQuantity unfulfilledQuantity requiresShipping
        customAttributes { key value }
        lineItemGroup { title quantity }
        variant { id }"""

ORDERS = f"""query Orders($first: Int!, $after: String, $query: String) {{
  orders(first: $first, after: $after, query: $query, sortKey: PROCESSED_AT, reverse: true) {{
    nodes {{
      {_ORDER}
    }}
    pageInfo {{ hasNextPage endCursor }}
  }}
}}"""

ORDER = f"""query Order($id: ID!) {{
  order(id: $id) {{
      {_ORDER}
      totalRefundedSet {{ shopMoney {{ amount currencyCode }} }}
      fulfillments(first: 20) {{ id status createdAt trackingInfo {{ company number url }} }}
  }}
}}"""

ORDER_LINES = f"""query OrderLines($id: ID!, $first: Int!, $after: String) {{
  order(id: $id) {{
    lineItems(first: $first, after: $after) {{
      nodes {{
        {_LINE}
      }}
      pageInfo {{ hasNextPage endCursor }}
    }}
  }}
}}"""

# Level 2 protected customer data: a query of its own, so that everything else works without that access.
ORDER_ADDRESS = """query OrderAddress($id: ID!) {
  order(id: $id) { shippingAddress { name company address1 address2 zip city countryCodeV2 } }
}"""

# ---------- what is left to pack ----------

_PACK_LINE = """id remainingQuantity productTitle variantTitle sku requiresShipping
          weight { unit value }
          variant { id }
          lineItem { lineItemGroup { title } customAttributes { key value } }"""

_PACK = """id status createdAt fulfillBy
      assignedLocation { name location { id } }
      deliveryMethod { methodType presentedName }
      supportedActions { action }
      order { id name processedAt note test cancelledAt displayFinancialStatus }"""

PACK = f"""query Pack($first: Int!, $after: String) {{
  fulfillmentOrders(first: $first, after: $after, sortKey: ID) {{
    nodes {{
      {_PACK}
      lineItems(first: 40) {{
        nodes {{
          {_PACK_LINE}
        }}
        pageInfo {{ hasNextPage }}
      }}
    }}
    pageInfo {{ hasNextPage endCursor }}
  }}
}}"""

PACK_LINES = f"""query PackLines($id: ID!, $first: Int!, $after: String) {{
  fulfillmentOrder(id: $id) {{
    lineItems(first: $first, after: $after) {{
      nodes {{
          {_PACK_LINE}
      }}
      pageInfo {{ hasNextPage endCursor }}
    }}
  }}
}}"""

ORDER_PACK = f"""query OrderPack($id: ID!, $first: Int!, $after: String) {{
  order(id: $id) {{
    fulfillmentOrders(first: $first, after: $after) {{
      nodes {{
        {_PACK}
      }}
      pageInfo {{ hasNextPage endCursor }}
    }}
  }}
}}"""

SHIP = """mutation Ship($fulfillment: FulfillmentInput!) {
  fulfillmentCreate(fulfillment: $fulfillment) { fulfillment { id status } userErrors { field message } }
}"""

SET_TRACKING = """mutation SetTracking($id: ID!, $tracking: FulfillmentTrackingInput!, $notify: Boolean) {
  fulfillmentTrackingInfoUpdate(fulfillmentId: $id, trackingInfoInput: $tracking, notifyCustomer: $notify) {
    fulfillment { id } userErrors { field message }
  }
}"""

# ---------- stock ----------

_STOCK = """id title sku price
      product { id title status }
      inventoryItem {
        id tracked
        inventoryLevels(first: 20) {
          nodes { location { id name } quantities(names: ["available", "on_hand", "committed"]) { name quantity } }
        }
      }"""

STOCK = f"""query Stock($first: Int!, $after: String, $query: String) {{
  productVariants(first: $first, after: $after, query: $query, sortKey: ID) {{
    nodes {{
      {_STOCK}
    }}
    pageInfo {{ hasNextPage endCursor }}
  }}
}}"""

VARIANT = f"""query Variant($id: ID!) {{
  productVariant(id: $id) {{
      {_STOCK}
  }}
}}"""

SET_STOCK = """mutation SetStock($input: InventorySetQuantitiesInput!, $key: String!) {
  inventorySetQuantities(input: $input) @idempotent(key: $key) {
    inventoryAdjustmentGroup { id } userErrors { code field message }
  }
}"""

ADJUST_STOCK = """mutation AdjustStock($input: InventoryAdjustQuantitiesInput!, $key: String!) {
  inventoryAdjustQuantities(input: $input) @idempotent(key: $key) {
    inventoryAdjustmentGroup { id } userErrors { code field message }
  }
}"""

# ---------- reports ----------

_TAX = f"taxLines {{ ratePercentage priceSet {MONEY} }}"

_SOLD = f"""id title variantTitle sku quantity currentQuantity
        originalTotalSet {MONEY} discountAllocations {{ allocatedAmountSet {MONEY} }}
        {_TAX}
        lineItemGroup {{ title }}
        variant {{ id }} product {{ id }}"""

SALES = f"""query Sales($first: Int!, $after: String, $query: String) {{
  orders(first: $first, after: $after, query: $query, sortKey: PROCESSED_AT) {{
    nodes {{
      id name processedAt cancelledAt test taxesIncluded displayFinancialStatus paymentGatewayNames
      totalPriceSet {MONEY} totalTaxSet {MONEY} totalRefundedSet {MONEY}
      lineItems(first: 30) {{
        nodes {{
          {_SOLD}
        }}
        pageInfo {{ hasNextPage }}
      }}
    }}
    pageInfo {{ hasNextPage endCursor }}
  }}
}}"""

SALES_LINES = f"""query SalesLines($id: ID!, $first: Int!, $after: String) {{
  order(id: $id) {{
    lineItems(first: $first, after: $after) {{
      nodes {{
          {_SOLD}
      }}
      pageInfo {{ hasNextPage endCursor }}
    }}
  }}
}}"""

MONEY_FLOW = f"""query MoneyFlow($id: ID!) {{
  order(id: $id) {{
    shippingLines(first: 20) {{ nodes {{ discountedPriceSet {MONEY} {_TAX} }} }}
    refunds(first: 50) {{
      id createdAt processedAt totalRefundedSet {MONEY}
      refundLineItems(first: 50) {{ nodes {{ totalTaxSet {MONEY} }} pageInfo {{ hasNextPage }} }}
      refundShippingLines(first: 10) {{ nodes {{ taxAmountSet {MONEY} }} }}
    }}
    transactions(first: 50) {{
      id kind status gateway processedAt test amountSet {MONEY}
      fees {{ amount {{ amount currencyCode }} taxAmount {{ amount }} }}
    }}
  }}
}}"""

# ---------- marketing ----------

PRODUCTS = """query Products($first: Int!, $after: String, $query: String) {
  products(first: $first, after: $after, query: $query, sortKey: TITLE) {
    nodes {
      id title handle status productType tags totalInventory tracksInventory onlineStoreUrl
      priceRangeV2 { minVariantPrice { amount currencyCode } maxVariantPrice { amount } }
    }
    pageInfo { hasNextPage endCursor }
  }
}"""

PRODUCT = """query Product($id: ID!) {
  product(id: $id) {
    id title handle status productType vendor tags descriptionHtml updatedAt onlineStoreUrl
    seo { title description }
    variants(first: 50) { nodes { id title sku price } pageInfo { hasNextPage } }
  }
}"""

UPDATE_PRODUCT = """mutation UpdateProduct($product: ProductUpdateInput!) {
  productUpdate(product: $product) { product { id title } userErrors { field message } }
}"""

DISCOUNTS = """query Discounts($first: Int!, $after: String) {
  discountNodes(first: $first, after: $after, sortKey: CREATED_AT, reverse: true) {
    nodes {
      id
      discount {
        __typename
        ... on DiscountCodeBasic {
          title status summary startsAt endsAt asyncUsageCount usageLimit codes(first: 3) { nodes { code } }
        }
        ... on DiscountCodeBxgy { title status summary startsAt endsAt codes(first: 3) { nodes { code } } }
        ... on DiscountCodeFreeShipping { title status summary startsAt endsAt codes(first: 3) { nodes { code } } }
        ... on DiscountAutomaticBasic { title status summary startsAt endsAt }
        ... on DiscountAutomaticBxgy { title status summary startsAt endsAt }
        ... on DiscountAutomaticFreeShipping { title status summary startsAt endsAt }
      }
    }
    pageInfo { hasNextPage endCursor }
  }
}"""

CREATE_DISCOUNT = """mutation CreateDiscount($discount: DiscountCodeBasicInput!) {
  discountCodeBasicCreate(basicCodeDiscount: $discount) {
    codeDiscountNode { id } userErrors { code field message }
  }
}"""

END_DISCOUNT = """mutation EndDiscount($id: ID!) {
  discountCodeDeactivate(id: $id) { codeDiscountNode { id } userErrors { code field message } }
}"""

DOCUMENTS = {
    name: value
    for name, value in dict(globals()).items()
    if isinstance(value, str) and value.startswith(("query ", "mutation "))
}
