##learning python
policy_name ="principal insurance"
policy_price = 1000
rider = "true"
ispolicyActive = True
print(policy_name)
print(policy_price)
print(rider)
print(type(ispolicyActive))

print(f"Policy name : {policy_name} and the price is : {policy_price} and rider is {rider}")
##string operations
text ="  this is a sample test string  "
print(text.strip())
print(text.upper())
print("Exclusion" in text)
##array operations
policy_types = ["Health" , "Life", "Motor"]
policy_types.append("travel")
print(policy_types)
print(len(policy_types))
print(policy_types[0])
print(policy_types[3])
print(policy_types[-1])
print(policy_types[1:3])
##dictionary operations
policy_details={
    "id":1,
    "name":"principal insurance",
    "price":1000,   
    "rider":True
}

print(policy_details)
print(policy_details["id"])
print(policy_details.get("name"))
print(policy_details.keys())
print(policy_details.values())
##for loop
for key,value in policy_details.items():
    print(f"{key} : {value}")



