WITH b AS (                                                   -- margin_base mein hour_band nahi hai, isliye yahin banao
  SELECT *,
         CASE WHEN hour_ist < 4  THEN '1 Night 00-04'
              WHEN hour_ist < 8  THEN '2 Early 04-08'
              WHEN hour_ist < 12 THEN '3 Morning 08-12'
              WHEN hour_ist < 17 THEN '4 Afternoon 12-17'
              WHEN hour_ist < 22 THEN '5 Evening 17-22'
              ELSE '6 Late 22-24' END AS hour_band
  FROM margin_base),
agg AS (                                                      -- city x hour band ke totals
  SELECT city, hour_band,
         count(*)                          AS orders,
         sum(gmv)                          AS gmv,
         sum(discount)                     AS discount,
         sum(0.22 * (gmv - discount))      AS goods_margin,
         sum(delivery_fee)                 AS delivery_fee,
         sum(rider_cost)                   AS rider_cost,
         sum(packaging_cost)               AS packaging
  FROM b
  GROUP BY city, hour_band),
store AS (                                                    -- night store cost per city: stores x 2300 x 56 raatein
  SELECT city, count(*) * 2300.0 * (SELECT n_nights FROM launch_days) AS store_cost
  FROM stores
  WHERE night_enabled
  GROUP BY city)
SELECT a.city, a.hour_band, a.orders,
       round(a.gmv / a.orders, 2)                                  AS aov,
       round(a.discount / a.orders, 2)                             AS discount_po,
       round((a.goods_margin + a.delivery_fee) / a.orders, 2)      AS net_revenue_po,
       round(a.rider_cost / a.orders, 2)                           AS rider_po,
       round(a.packaging / a.orders, 2)                            AS packaging_po,
       round(coalesce(s.store_cost, 0) / a.orders, 2)              AS store_po,
       round((a.goods_margin + a.delivery_fee - a.rider_cost - a.packaging
              - coalesce(s.store_cost, 0)) / a.orders, 2)          AS cm_po
FROM agg a
LEFT JOIN store s ON s.city = a.city AND a.hour_band = '1 Night 00-04'   -- store cost sirf night band mein
ORDER BY a.city, a.hour_band